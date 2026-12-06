using System;
using System.Linq;
using dnlib.DotNet;
using dnlib.DotNet.Emit;

// mode "logo":  CheckUpdate.ShowLogo passes SDKType.HIVE_SDK (2) to UILoginLogo.Init -> Global boot logo sequence (Glohow notice + logo.usm)
// mode "movie": CheckUpdate.PlayMovie / SetUIVisibleWithMoviePlay compare s_GameSDKType with 2; make both always take the Hive branch
//               (download-screen CRI movie). Same effect on TSI as the Android patch (== 2 || == 0), docs/cn-android-reconstruction.md section 9.
string mode = args[0], src = args[1], dst = args[2];
var mod = ModuleDefMD.Load(src);
var checkUpdate = mod.Types.First(t => t.FullName == "GameToLua.CheckUpdate");
int total = 0;
if (mode == "logo")
{
    var ins = checkUpdate.Methods.First(m => m.Name == "ShowLogo").Body.Instructions;
    for (int i = 1; i < ins.Count; i++)
        if ((ins[i].OpCode == OpCodes.Call || ins[i].OpCode == OpCodes.Callvirt) && ins[i].Operand is IMethod im && im.Name == "Init" && im.DeclaringType.Name == "UILoginLogo")
        {
            var prev = ins[i - 1];
            if (prev.OpCode == OpCodes.Ldc_I4_2) { Console.WriteLine("logo: already patched"); continue; }
            if (prev.OpCode != OpCodes.Ldsfld || !(prev.Operand is IField f && f.Name == "s_GameSDKType")) throw new Exception("unexpected argument instruction");
            prev.OpCode = OpCodes.Ldc_I4_2; prev.Operand = null; total++;
        }
}
else if (mode == "movie")
{
    foreach (var name in new[] { "PlayMovie", "SetUIVisibleWithMoviePlay" })
    {
        var m = checkUpdate.Methods.Single(x => x.Name == name);
        var ins = m.Body.Instructions; int n = 0;
        for (int i = 0; i + 1 < ins.Count; i++)
            if (ins[i].OpCode == OpCodes.Ldsfld && ins[i].Operand is IField f && f.Name == "s_GameSDKType" && ins[i + 1].OpCode == OpCodes.Ldc_I4_2)
            {
                Console.WriteLine($"{name}: IL_{ins[i].Offset:X4} ldsfld s_GameSDKType; ldc.i4.2; {ins[i + 2].OpCode} -> ldc.i4.2; ldc.i4.2; {ins[i + 2].OpCode}");
                ins[i].OpCode = OpCodes.Ldc_I4_2; ins[i].Operand = null; n++;
            }
        if (n != 1) throw new Exception($"{name}: expected exactly one gate, found {n}");
        total += n;
    }
}
else throw new Exception("mode");
mod.Write(dst);
Console.WriteLine($"{mode}: patched {total} site(s); wrote {dst}");