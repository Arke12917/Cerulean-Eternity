using System;
using System.Linq;
using dnlib.DotNet;
using dnlib.DotNet.Emit;

// Global Android: Assembly-CSharp.dll, Game.HiveSDKManager.Login, null PlayerInfo guard (patch record D3).
//
// Login passes two callbacks (the compiler-made closures `<Login>b__0` and `<Login>b__1` of `<>c__DisplayClass3_0`). When the sign-in succeeds they read
// `playerId` from the PlayerInfo argument and store it in HiveSDKManager.playerId. On a re-signed build the success branch runs while the argument is still
// null (the Hive call never really completed), so the read threw a NullReferenceException before login finished.
//
// In each closure, right before `ldarg.2; ldfld ProfileInfo::playerId; stsfld HiveSDKManager::playerId`, this inserts `ldarg.2; brfalse.s <the instruction
// after the stsfld>`: a null argument skips the store. It is IL only because the Hive types (hive.*) are in the app's native code, so C# cannot be recompiled.
// Usage: dotnet hivelogin.dll <in.dll> <out.dll>
string src = args[0], dst = args[1];
var mod = ModuleDefMD.Load(src);
var holder = mod.GetTypes().First(t => t.Name == "<>c__DisplayClass3_0" && t.DeclaringType?.FullName == "Game.HiveSDKManager");
int patched = 0;
foreach (var name in new[] { "<Login>b__0", "<Login>b__1" })
{
    var method = holder.Methods.First(m => m.Name == name);
    var ins = method.Body.Instructions;
    int at = -1;
    for (int i = 1; i + 2 < ins.Count; i++)
    {
        if (ins[i].OpCode == OpCodes.Ldfld && ins[i].Operand is IField f && f.Name == "playerId" && f.DeclaringType.Name == "ProfileInfo"
            && ins[i - 1].OpCode == OpCodes.Ldarg_2 && ins[i + 1].OpCode == OpCodes.Stsfld)
        {
            if (at >= 0) throw new Exception($"{name}: the playerId read is there twice");
            at = i - 1;
        }
    }
    if (at < 0) throw new Exception($"{name}: the playerId read was not found");
    if (at >= 2 && ins[at - 1].OpCode == OpCodes.Brfalse_S && ins[at - 2].OpCode == OpCodes.Ldarg_2) { Console.WriteLine($"{name}: already guarded"); continue; }
    var after = ins[at + 3];
    ins.Insert(at, Instruction.Create(OpCodes.Ldarg_2));
    ins.Insert(at + 1, Instruction.Create(OpCodes.Brfalse_S, after));
    method.Body.UpdateInstructionOffsets();
    patched++;
    Console.WriteLine($"{name}: guard inserted before IL_{ins[at + 2].Offset:X4}");
}
mod.Write(dst);
Console.WriteLine($"hivelogin: {patched} closure(s) patched; wrote {dst}");
