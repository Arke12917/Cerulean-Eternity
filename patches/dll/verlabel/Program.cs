using System;
using System.Linq;
using System.Text;
using dnlib.DotNet;
using dnlib.DotNet.Emit;

// Two modes, both for the download-screen version label (#106 / D9):
//
// mode "verlabel" <in.dll> <out.dll>: GameToLua.CheckUpdate assigns s_VersionText.text = "Ver:" + GameConfigs.GetRemoteVersionStr(...).
//   Replace that single ldstr "Ver:" with ldstr "Cerulean Eternity " so the content-download screen reads
//   "Cerulean Eternity 1.2.100.473 GLAndroid" instead of "Ver:1.2.100.473 GLAndroid".
//   Display-only: GetRemoteVersionStr()/GetResVersionStr() themselves are untouched, so the update check and
//   TrackManager's version tag are unaffected. The Lua twin of this change is the title-screen label (login.lua, i18n 407).
//
// mode "ildump" <in.dll> <TypeFullName>: print every instruction (IL offset, opcode, operand) of every method of that
//   type, so the patch record can carry an instruction-level before/after diff (docs/client-patches/README.md rule 1).
//   This ilspycmd build has no --il switch, hence dumping with dnlib directly.
string mode = args[0], src = args[1];
string OLD = "Ver:", NEW = "Cerulean Eternity ";
var mod = ModuleDefMD.Load(src);
switch (mode)
{
    case "verlabel":
    {
        string dst = args[2];
        int total = 0;
        foreach (var t in mod.Types)
            foreach (var m in t.Methods.Where(x => x.HasBody))
            {
                var ins = m.Body.Instructions;
                for (int i = 0; i < ins.Count; i++)
                {
                    if (ins[i].OpCode != OpCodes.Ldstr || !(ins[i].Operand is string s)) continue;
                    if (s != OLD) continue;
                    // sanity: the site must feed a string concat whose other operand is GetRemoteVersionStr
                    bool ok = ins.Skip(i + 1).Take(6).Any(x => (x.OpCode == OpCodes.Call || x.OpCode == OpCodes.Callvirt) && x.Operand is IMethod im && im.Name == "GetRemoteVersionStr");
                    if (!ok) throw new Exception($"{t.FullName}::{m.Name}: ldstr \"Ver:\" at IL_{ins[i].Offset:X4} is not the version-text site");
                    ins[i].Operand = NEW; total++;
                }
            }
        if (total != 1) throw new Exception($"expected exactly one version-text site, found {total}");
        mod.Write(dst);
        Console.WriteLine($"verlabel: patched {total} site ({OLD} -> {NEW}); wrote {dst}");
        break;
    }
    case "iosinit":
    {
        // hybrid iOS only (D10): the download-screen label is "Cerulean Eternity " + GameConfigs.GetRemoteVersionStr(..) = "Cerulean Eternity 1.2.230.xxx CNiOS".
        // Right after that call insert  ldstr "CNiOS"; ldstr "HY-iOS"; callvirt String.Replace(string,string)  so the label reads "... HY-iOS".
        // GetRemoteVersionStr()/GetResVersionStr() themselves stay untouched (GetResVersionStr feeds TrackManager.Init); the Lua twin is the title-screen label (login.lua, lua #107).
        string dst = args[2];
        var replace = mod.Import(typeof(string).GetMethod("Replace", new[] { typeof(string), typeof(string) }));
        int total = 0;
        foreach (var t in mod.Types)
            foreach (var m in t.Methods.Where(x => x.HasBody))
            {
                var ins = m.Body.Instructions;
                for (int i = 0; i < ins.Count; i++)
                {
                    if (!(ins[i].OpCode == OpCodes.Call || ins[i].OpCode == OpCodes.Callvirt) || !(ins[i].Operand is IMethod im) || im.Name != "GetRemoteVersionStr") continue;
                    bool ok = ins.Skip(Math.Max(0, i - 6)).Take(6).Any(x => x.OpCode == OpCodes.Ldstr && x.Operand is string ss && ss == "Cerulean Eternity ");
                    if (!ok) continue;
                    ins.Insert(i + 1, new Instruction(OpCodes.Ldstr, "CNiOS"));
                    ins.Insert(i + 2, new Instruction(OpCodes.Ldstr, "HY-iOS"));
                    ins.Insert(i + 3, new Instruction(OpCodes.Callvirt, replace));
                    m.Body.UpdateInstructionOffsets();
                    total++; i += 3;
                    Console.WriteLine($"iosinit: {t.FullName}::{m.Name} patched after IL (call GetRemoteVersionStr)");
                }
            }
        if (total != 1) throw new Exception($"expected exactly one version-text site, found {total}");
        mod.Write(dst);
        Console.WriteLine($"iosinit: wrote {dst}");
        break;
    }
    case "ildump":
    {
        string typ = args[2];
        var sb = new StringBuilder();
        foreach (var t in mod.Types.Where(x => x.FullName == typ))
            foreach (var m in t.Methods.OrderBy(x => x.MDToken.Raw))
            {
                sb.AppendLine($"// {m.FullName}");
                if (!m.HasBody) { sb.AppendLine(); continue; }
                foreach (var v in m.Body.Variables) sb.AppendLine($"//   .local [{v.Index}] {v.Type}");
                foreach (var i in m.Body.Instructions)
                {
                    string op = i.Operand switch
                    {
                        null => "",
                        string s => "\"" + s.Replace("\n", "\\n") + "\"",
                        IMethod im => im.FullName,
                        IField f => f.FullName,
                        ITypeDefOrRef td => td.FullName,
                        _ => i.Operand.ToString()
                    };
                    sb.AppendLine($"IL_{i.Offset:X4}: {i.OpCode.Name} {op}".TrimEnd());
                }
                sb.AppendLine();
            }
        Console.Write(sb.ToString());
        break;
    }
    default: throw new Exception("mode");
}
