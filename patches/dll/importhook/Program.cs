using System;
using System.Linq;
using System.Text;
using dnlib.DotNet;
using dnlib.DotNet.Emit;

// Import hook for the installer (docs/installer-spike/README.md, deployment task D4): lets the game take its update files from a folder on the phone
// instead of downloading them, so a file the installer rebuilt from the player's own originals (and the CN-derived content that must never be hosted) reaches the game.
//
// mode "import" <in.dll> <out.dll> [folder]:
//   adds  Game.GameConfigs.FindImportedFile(string name, string md5) : string  -> "file://<folder><name>" when that file exists and its md5 equals the manifest row's md5, else null (any IO error = null)
//   and   Game.GameConfigs.GetAssetBundleFileUrl(uuid, name, md5, url)  starts with:  r = FindImportedFile(name, md5); if (r != null) return r;
//   GetAssetBundleFileUrl is the one place both download tasks build a file's URL from, so the rest of the updater (WebClient download, md5 check against the manifest, MoveFile into update/,
//   local version record, progress, retries) runs unchanged on the imported file: a missing or wrong file just falls through to the normal download.
// FOLDER "@ios" (hybrid iOS, docs/client-patches/ios_hybrid/picker/): no fixed folder. GetImportFolder() reads Documents/BlackBeaconImport.path, which the native library libbbpick writes
//   (the folder the player picked, bookmarked and re-opened at every launch); with no such file it falls back to Documents/BlackBeaconImport/ (visible in the Files app). With "@ios" the address
//   gate's startup prompt is not a dialog of ours: when the address bundle is missing CheckIsStaging writes the marker file Documents/BlackBeaconNeedFolder.txt (once) and keeps returning false;
//   the native library sees the marker and shows the folder-picker alert and the errors. NO C# -> native calls: HybridCLR does not run P/Invoke methods declared in this hot-update assembly
//   (device log 2026-12-05: "ExecutionEngineException: Method body is null. Game.BBNative::bb_init", metadata correct), so the two sides only exchange these small files.
// FOLDER "@dyn=<fallback folder>" (Android, 2026-12-05, same file protocol as "@ios"): GetImportFolder() reads <persistentDataPath>/BlackBeaconImport.path (written by the Android picker component,
//   com.beacon.picker.BBPicker, which watches for the marker BlackBeaconNeedFolder.txt); with no such file it returns the fixed fallback folder (Download/BlackBeaconImport/ or BlackBeaconImportCN/), so the
//   old manual route keeps working. On Android persistentDataPath is the app's own external files dir: no permission needed for the two small files, only for reading the picked folder.
// mode "gate" <in.dll> <out.dll> <ImportGate.dll>: the import-folder rules of D15 (see GateMerge.cs); run after `import` and `addressgate`.
// mode "regate" <in.dll> <out.dll> <ImportGate.dll>: replaces the method bodies of the Game.ImportGate class in a DLL that `gate` already patched (the helper's members must be the same).
// mode "ceupdate" <in.dll> <out.dll> <CeUpdate.dll>: the in-game updater (patches/dll/updater) is copied in and run at the head of CheckUpdateMd5 (see GateMerge.cs); run after `gate`.
// mode "ildump" <in.dll> <TypeFullName>: instruction dump of every method of a type, for the patch record's before/after diff.
string mode = args[0], src = args[1];
var mod = ModuleDefMD.Load(src);
switch (mode)
{
    case "import":
    {
        string dst = args[2];
        string folder = args.Length > 3 ? args[3] : "/storage/emulated/0/Download/BlackBeaconImport/";
        var cor = mod.CorLibTypes;
        var tString = cor.String;
        var fileT = cor.GetTypeRef("System.IO", "File");
        var strT = cor.GetTypeRef("System", "String");
        var cmpT = cor.GetTypeRef("System", "StringComparison");
        var excT = cor.GetTypeRef("System", "Exception");
        var exists = new MemberRefUser(mod, "Exists", MethodSig.CreateStatic(cor.Boolean, tString), fileT);
        var readAll = new MemberRefUser(mod, "ReadAllBytes", MethodSig.CreateStatic(new SZArraySig(cor.Byte), tString), fileT);
        var concat = new MemberRefUser(mod, "Concat", MethodSig.CreateStatic(tString, tString, tString), strT);
        var equals = new MemberRefUser(mod, "Equals", MethodSig.CreateStatic(cor.Boolean, tString, tString, new ValueTypeSig(cmpT)), strT);
        var md5 = mod.Types.Single(t => t.FullName == "GameToLua.MD5Helper").Methods.Single(m => m.Name == "ComputeHash" && m.Parameters.Count == 1 && m.Parameters[0].Type.FullName == "System.Byte[]");
        var md5File = mod.Types.Single(t => t.FullName == "GameToLua.MD5Helper").Methods.Single(m => m.Name == "ComputeFileHash" && m.Parameters.Count == 1 && m.Parameters[0].Type.FullName == "System.String");
        var cfg = mod.Types.Single(t => t.FullName == "Game.GameConfigs");
        if (cfg.Methods.Any(m => m.Name == "FindImportedFile")) throw new Exception("already patched");
        var target = cfg.Methods.Single(m => m.Name == "GetAssetBundleFileUrl");
        bool dyn = folder.StartsWith("@");
        string fallback = dyn && folder.Contains("=") ? folder.Substring(folder.IndexOf('=') + 1) : null;
        MethodDef getFolder = dyn ? EnsureIosNative(mod, cfg, fallback).getFolder : null;
        Instruction FolderInstr() => dyn ? Instruction.Create(OpCodes.Call, getFolder) : Instruction.Create(OpCodes.Ldstr, folder);

        // static string FindImportedFile(string name, string md5)
        var find = new MethodDefUser("FindImportedFile", MethodSig.CreateStatic(tString, tString, tString), MethodAttributes.Public | MethodAttributes.Static | MethodAttributes.HideBySig);
        cfg.Methods.Add(find);
        var body = new CilBody { InitLocals = true };
        find.Body = body;
        var path = new Local(tString); var result = new Local(tString);
        body.Variables.Add(path); body.Variables.Add(result);
        var il = body.Instructions;
        var leave = Instruction.Create(OpCodes.Leave, (Instruction)null);
        var pop = Instruction.Create(OpCodes.Pop);
        var end = Instruction.Create(OpCodes.Ldloc, result);
        var tryStart = Instruction.Create(OpCodes.Ldloc, path);
        il.Add(FolderInstr()); il.Add(Instruction.Create(OpCodes.Ldarg, find.Parameters[0])); il.Add(Instruction.Create(OpCodes.Call, concat)); il.Add(Instruction.Create(OpCodes.Stloc, path));
        il.Add(Instruction.Create(OpCodes.Ldnull)); il.Add(Instruction.Create(OpCodes.Stloc, result));
        il.Add(tryStart); il.Add(Instruction.Create(OpCodes.Call, exists)); il.Add(Instruction.Create(OpCodes.Brfalse, leave));
        if (dyn) { il.Add(Instruction.Create(OpCodes.Ldloc, path)); il.Add(Instruction.Create(OpCodes.Call, md5File)); }      // iOS: hash from the file stream, the whole file is never held in memory (the picked folder holds videos of hundreds of MB)
        else { il.Add(Instruction.Create(OpCodes.Ldloc, path)); il.Add(Instruction.Create(OpCodes.Call, readAll)); il.Add(Instruction.Create(OpCodes.Call, md5)); }
        il.Add(Instruction.Create(OpCodes.Ldarg, find.Parameters[1])); il.Add(Instruction.Create(OpCodes.Ldc_I4_5)); il.Add(Instruction.Create(OpCodes.Call, equals)); il.Add(Instruction.Create(OpCodes.Brfalse, leave));
        il.Add(Instruction.Create(OpCodes.Ldstr, "file://")); il.Add(Instruction.Create(OpCodes.Ldloc, path)); il.Add(Instruction.Create(OpCodes.Call, concat)); il.Add(Instruction.Create(OpCodes.Stloc, result));
        il.Add(leave); leave.Operand = end;
        il.Add(pop); il.Add(Instruction.Create(OpCodes.Leave, end));
        il.Add(end); il.Add(Instruction.Create(OpCodes.Ret));
        body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { TryStart = tryStart, TryEnd = pop, HandlerStart = pop, HandlerEnd = end, CatchType = excT });
        body.UpdateInstructionOffsets();

        // GetAssetBundleFileUrl prologue:  string r = FindImportedFile(name, md5); if (r != null) return r;
        var tb = target.Body; var first = tb.Instructions[0];
        var r = new Local(tString); tb.Variables.Add(r);
        var pro = new[] {
            Instruction.Create(OpCodes.Ldarg, target.Parameters[1]), Instruction.Create(OpCodes.Ldarg, target.Parameters[2]), Instruction.Create(OpCodes.Call, find),
            Instruction.Create(OpCodes.Stloc, r), Instruction.Create(OpCodes.Ldloc, r), Instruction.Create(OpCodes.Brfalse, first), Instruction.Create(OpCodes.Ldloc, r), Instruction.Create(OpCodes.Ret) };
        for (int i = 0; i < pro.Length; i++) tb.Instructions.Insert(i, pro[i]);
        tb.UpdateInstructionOffsets();
        mod.Write(dst);
        Console.WriteLine($"import: added FindImportedFile + prologue in GetAssetBundleFileUrl (folder {folder}); wrote {dst}");
        break;
    }
    case "gate":
    {
        GateMerge.Run(mod, args[3], args[2]);
        break;
    }
    case "ceupdate":
    {
        GateMerge.RunUpdater(mod, args[3], args[2]);
        break;
    }
    case "regate":
    {
        GateMerge.Replace(mod, args[3], args[2]);
        break;
    }
    case "ildump":
    {
        string typ = args[2];
        var sb = new StringBuilder();
        foreach (var t in mod.GetTypes().Where(x => x.FullName == typ))
            foreach (var m in t.Methods.OrderBy(x => x.MDToken.Raw))
            {
                sb.AppendLine($"// {m.FullName}");
                if (!m.HasBody) { sb.AppendLine(); continue; }
                foreach (var v in m.Body.Variables) sb.AppendLine($"//   .local [{v.Index}] {v.Type}");
                foreach (var i in m.Body.Instructions)
                {
                    string op = i.Operand switch { null => "", string s => "\"" + s.Replace("\n", "\\n") + "\"", IMethod im => im.FullName, IField f => f.FullName, ITypeDefOrRef td => td.FullName, Instruction ti => "IL_" + ti.Offset.ToString("X4"), _ => i.Operand.ToString() };
                    sb.AppendLine($"IL_{i.Offset:X4}: {i.OpCode.Name} {op}".TrimEnd());
                }
                foreach (var h in m.Body.ExceptionHandlers) sb.AppendLine($"//   .{h.HandlerType} try IL_{h.TryStart.Offset:X4}-IL_{h.TryEnd.Offset:X4} handler IL_{h.HandlerStart.Offset:X4}-IL_{h.HandlerEnd.Offset:X4} {h.CatchType}");
                sb.AppendLine();
            }
        Console.Write(sb.ToString());
        break;
    }
    case "addressgate":
    {
        // The server address comes from the bundle assets/product/common/gameconfigs.prefab (GameConfigs.HotfixUrls). The APK carries the ORIGINAL one (the shut-down CDN); ours reaches the
        // phone as a patched copy. A fresh install has only the original, so the game would call the dead CDN. This patch makes the address bundle a hard requirement:
        //  1. LoadDll.LoadBundleCoroutine: for that one bundle the path is chosen by Game.GameConfigs.PickBundlePath(chosen, name, packagePath):
        //       the copy in the import folder first, else whatever the normal rule chose (an update/ copy that matches the local record); if that is the APK's own copy, AddressBundleMissing = true.
        //  2. CheckUpdate.CheckIsStaging (the second startup task = the first CDN request) starts with: if (AddressBundleMissing) { show the error once; return false; }  -> no CDN request, the task never finishes.
        string dst = args[2];
        string folder = args.Length > 3 ? args[3] : "/storage/emulated/0/Download/BlackBeaconImport/";
        const string ADDRESS_BUNDLE = "6712a05740da999dbb9427c4fbb05d64.ab";   // MD5Helper.ComputeHash("assets/product/common/gameconfigs.prefab") + ".ab"
        const string MESSAGE = "unable to load patched address bundle";
        var cor = mod.CorLibTypes;
        var tString = cor.String;
        var strT = cor.GetTypeRef("System", "String");
        var fileT = cor.GetTypeRef("System.IO", "File");
        var excT = cor.GetTypeRef("System", "Exception");
        var exists = new MemberRefUser(mod, "Exists", MethodSig.CreateStatic(cor.Boolean, tString), fileT);
        var concat = new MemberRefUser(mod, "Concat", MethodSig.CreateStatic(tString, tString, tString), strT);
        var equals = new MemberRefUser(mod, "Equals", MethodSig.CreateStatic(cor.Boolean, tString, tString), strT);
        var cfg = mod.Types.Single(t => t.FullName == "Game.GameConfigs");
        if (cfg.Methods.Any(m => m.Name == "PickBundlePath")) throw new Exception("already patched");
        bool dyn = folder.StartsWith("@");
        string fallback = dyn && folder.Contains("=") ? folder.Substring(folder.IndexOf('=') + 1) : null;
        var ios = dyn ? EnsureIosNative(mod, cfg, fallback) : default;
        Instruction FolderInstr() => dyn ? Instruction.Create(OpCodes.Call, ios.getFolder) : Instruction.Create(OpCodes.Ldstr, folder);
        var missing = new FieldDefUser("AddressBundleMissing", new FieldSig(cor.Boolean), FieldAttributes.Public | FieldAttributes.Static);
        cfg.Fields.Add(missing);

        // static string PickBundlePath(string chosen, string name, string packagePath)
        var pick = new MethodDefUser("PickBundlePath", MethodSig.CreateStatic(tString, tString, tString, tString), MethodAttributes.Public | MethodAttributes.Static | MethodAttributes.HideBySig);
        cfg.Methods.Add(pick);
        var body = new CilBody { InitLocals = true }; pick.Body = body;
        var imp = new Local(tString); var res = new Local(tString); body.Variables.Add(imp); body.Variables.Add(res);
        var il = body.Instructions;
        var l1 = FolderInstr();
        var tryStart = Instruction.Create(OpCodes.Ldloc, imp);
        var leave = Instruction.Create(OpCodes.Leave, (Instruction)null);
        var pop = Instruction.Create(OpCodes.Pop);
        var end = Instruction.Create(OpCodes.Ldloc, res);
        var l2 = Instruction.Create(OpCodes.Ldarg, pick.Parameters[0]);
        il.Add(Instruction.Create(OpCodes.Ldarg, pick.Parameters[1])); il.Add(Instruction.Create(OpCodes.Ldstr, ADDRESS_BUNDLE)); il.Add(Instruction.Create(OpCodes.Call, equals)); il.Add(Instruction.Create(OpCodes.Brtrue, l1));
        il.Add(Instruction.Create(OpCodes.Ldarg, pick.Parameters[0])); il.Add(Instruction.Create(OpCodes.Ret));
        il.Add(l1); il.Add(Instruction.Create(OpCodes.Ldarg, pick.Parameters[1])); il.Add(Instruction.Create(OpCodes.Call, concat)); il.Add(Instruction.Create(OpCodes.Stloc, imp));
        il.Add(Instruction.Create(OpCodes.Ldnull)); il.Add(Instruction.Create(OpCodes.Stloc, res));
        il.Add(tryStart); il.Add(Instruction.Create(OpCodes.Call, exists)); il.Add(Instruction.Create(OpCodes.Brfalse, leave));
        il.Add(Instruction.Create(OpCodes.Ldloc, imp)); il.Add(Instruction.Create(OpCodes.Stloc, res));
        il.Add(leave); leave.Operand = end;
        il.Add(pop); il.Add(Instruction.Create(OpCodes.Leave, end));
        il.Add(end); il.Add(Instruction.Create(OpCodes.Brfalse, l2));
        il.Add(Instruction.Create(OpCodes.Ldc_I4_0)); il.Add(Instruction.Create(OpCodes.Stsfld, missing)); il.Add(Instruction.Create(OpCodes.Ldloc, res)); il.Add(Instruction.Create(OpCodes.Ret));
        il.Add(l2); il.Add(Instruction.Create(OpCodes.Ldarg, pick.Parameters[2])); il.Add(Instruction.Create(OpCodes.Call, equals)); il.Add(Instruction.Create(OpCodes.Stsfld, missing));
        il.Add(Instruction.Create(OpCodes.Ldarg, pick.Parameters[0])); il.Add(Instruction.Create(OpCodes.Ret));
        body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { TryStart = tryStart, TryEnd = pop, HandlerStart = pop, HandlerEnd = end, CatchType = excT });
        body.UpdateInstructionOffsets();

        // 1. LoadBundleCoroutine.MoveNext: the arg of AssetBundle.LoadFromFileAsync (ldloc.1 = chosen) becomes PickBundlePath(chosen, name = V_2, packagePath = V_4)
        var sm = mod.Types.Single(t => t.FullName == "GameToLua.LoadDll").NestedTypes.Single(t => t.Name.StartsWith("<LoadBundleCoroutine>d__"));
        var mn = sm.Methods.Single(m => m.Name == "MoveNext"); var ins = mn.Body.Instructions;
        int at = -1;
        for (int i = 1; i < ins.Count; i++) if (ins[i].OpCode == OpCodes.Call && ins[i].Operand is IMethod im && im.Name == "LoadFromFileAsync") { if (at >= 0) throw new Exception("two LoadFromFileAsync"); at = i; }
        if (at < 1 || ins[at - 1].OpCode != OpCodes.Ldloc_1) throw new Exception("LoadFromFileAsync site not as expected");
        ins.Insert(at, Instruction.Create(OpCodes.Ldloc, mn.Body.Variables[2]));
        ins.Insert(at + 1, Instruction.Create(OpCodes.Ldloc, mn.Body.Variables[4]));
        ins.Insert(at + 2, Instruction.Create(OpCodes.Call, pick));
        mn.Body.UpdateInstructionOffsets();

        // 2. CheckUpdate.CheckIsStaging prologue
        var chk = mod.Types.Single(t => t.FullName == "GameToLua.CheckUpdate");
        var staging = chk.Methods.Single(m => m.Name == "CheckIsStaging");
        var dummy = chk.Fields.Single(f => f.Name == "s_DummyCount"); if (dummy.FieldType.FullName != "System.Int32") throw new Exception("s_DummyCount is not int");
        var quit = chk.Methods.Single(m => m.Name == "QuitApplication" && m.IsStatic);
        var i18n = chk.Methods.Single(m => m.Name == "GetI18nStr");
        var notify = chk.Methods.Single(m => m.Name == "ShowNotifyMsg");
        IMethod actionCtor = null;
        foreach (var t in chk.Methods.Where(m => m.HasBody)) foreach (var x in t.Body.Instructions) if (x.OpCode == OpCodes.Newobj && x.Operand is IMethod nm && nm.DeclaringType.Name == "UnityAction" && nm.Name == ".ctor") actionCtor = nm;
        if (actionCtor == null) throw new Exception("no UnityAction ctor reference found");
        var sb2 = staging.Body.Instructions; var first = sb2[0];
        if (dyn)
        {
            // iOS: if (AddressBundleMissing) { if (IosShown == 0) { IosShown = 1; try { File.WriteAllText(persistentDataPath + "/BlackBeaconNeedFolder.txt", "1"); } catch { } } return false; }
            var wt = new MemberRefUser(mod, "WriteAllText", MethodSig.CreateStatic(cor.Void, tString, tString), fileT);
            var done2 = Instruction.Create(OpCodes.Ldc_I4_0);
            var wTry = Instruction.Create(OpCodes.Call, ios.pdp); var wHandler = Instruction.Create(OpCodes.Pop);
            var list = new System.Collections.Generic.List<Instruction> {
                Instruction.Create(OpCodes.Ldsfld, missing), Instruction.Create(OpCodes.Brfalse, first),
                Instruction.Create(OpCodes.Ldsfld, ios.shown), Instruction.Create(OpCodes.Brtrue, done2),
                Instruction.Create(OpCodes.Ldc_I4_1), Instruction.Create(OpCodes.Stsfld, ios.shown),
                wTry, Instruction.Create(OpCodes.Ldstr, "/BlackBeaconNeedFolder.txt"), Instruction.Create(OpCodes.Call, concat), Instruction.Create(OpCodes.Ldstr, "1"), Instruction.Create(OpCodes.Call, wt), Instruction.Create(OpCodes.Leave, done2),
                wHandler, Instruction.Create(OpCodes.Leave, done2),
                done2, Instruction.Create(OpCodes.Ret) };
            for (int i = 0; i < list.Count; i++) sb2.Insert(i, list[i]);
            staging.Body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { TryStart = wTry, TryEnd = wHandler, HandlerStart = wHandler, HandlerEnd = done2, CatchType = excT });
            staging.Body.UpdateInstructionOffsets();
            mod.Write(dst);
            Console.WriteLine($"addressgate (ios): PickBundlePath + AddressBundleMissing + marker-file gate added, LoadBundleCoroutine patched at IL_{ins[at].Offset:X4}; wrote {dst}");
            break;
        }
        var done = Instruction.Create(OpCodes.Ldc_I4_0);
        var pro = new[] {
            Instruction.Create(OpCodes.Ldsfld, missing), Instruction.Create(OpCodes.Brfalse, first),
            Instruction.Create(OpCodes.Ldsfld, dummy), Instruction.Create(OpCodes.Brtrue, done),
            Instruction.Create(OpCodes.Ldc_I4_1), Instruction.Create(OpCodes.Stsfld, dummy),
            Instruction.Create(OpCodes.Ldnull), Instruction.Create(OpCodes.Ldftn, quit), Instruction.Create(OpCodes.Newobj, actionCtor),
            Instruction.Create(OpCodes.Ldstr, MESSAGE),
            Instruction.Create(OpCodes.Ldc_I4_S, (sbyte)10), Instruction.Create(OpCodes.Call, i18n),
            Instruction.Create(OpCodes.Ldc_I4_S, (sbyte)9), Instruction.Create(OpCodes.Call, i18n),     // button label = the game's own "Exit Game" (i18n 9; 8 is "Retry")
            Instruction.Create(OpCodes.Ldstr, ""), Instruction.Create(OpCodes.Ldnull),
            Instruction.Create(OpCodes.Ldc_I4_1), Instruction.Create(OpCodes.Ldc_I4_1), Instruction.Create(OpCodes.Ldc_I4_1),
            Instruction.Create(OpCodes.Call, notify),
            done, Instruction.Create(OpCodes.Ret) };
        for (int i = 0; i < pro.Length; i++) sb2.Insert(i, pro[i]);
        staging.Body.UpdateInstructionOffsets();
        mod.Write(dst);
        Console.WriteLine($"addressgate: PickBundlePath + AddressBundleMissing added, LoadBundleCoroutine patched at IL_{ins[at].Offset:X4}, CheckIsStaging prologue added (folder {folder}); wrote {dst}");
        break;
    }
    case "pinvoke":
    {
        // list every P/Invoke (ImplMap) method of the module: name, library, entry point, attribute flags (how the game's own natives are declared, to match them)
        foreach (var t in mod.GetTypes()) foreach (var m in t.Methods.Where(x => x.IsPinvokeImpl || x.ImplMap != null))
            Console.WriteLine($"{t.FullName}::{m.Name} flags={m.Attributes} impl={m.ImplAttributes} map={(m.ImplMap == null ? "none" : m.ImplMap.Module?.Name + "|" + m.ImplMap.Name + "|" + m.ImplMap.Attributes)} rva={m.RVA} body={m.HasBody}");
        break;
    }
    case "nested":
    {
        // list the nested types of a type with their fields and the IL of MoveNext (state machines of iterator / async methods)
        string typ = args[2], pick = args[3];
        var parent = mod.Types.Single(x => x.FullName == typ);
        foreach (var nt in parent.NestedTypes.Where(x => x.Name.StartsWith(pick)))
        {
            Console.WriteLine("// " + nt.FullName);
            foreach (var f in nt.Fields) Console.WriteLine("//   field " + f.Name + " : " + f.FieldType);
            foreach (var m in nt.Methods.Where(x => x.Name == "MoveNext"))
                foreach (var i in m.Body.Instructions)
                    Console.WriteLine($"IL_{i.Offset:X4}: {i.OpCode.Name} " + (i.Operand switch { null => "", string t => "\"" + t + "\"", IMethod im => im.FullName, IField fl => fl.FullName, Instruction ti => "IL_" + ti.Offset.ToString("X4"), _ => i.Operand.ToString() }));
        }
        break;
    }
    default: throw new Exception("mode");
}

// Hybrid iOS side (idempotent): on Game.GameConfigs  static int IosShown, static IMethod pdp (UnityEngine.Application.get_persistentDataPath), static string GetImportFolder().
//   GetImportFolder() { string res = null; try { string p = persistentDataPath + "/BlackBeaconImport.path"; if (File.Exists(p)) res = File.ReadAllText(p); } catch { }
//                       if (res == null) res = persistentDataPath + "/BlackBeaconImport/"; return res; }
(MethodDef getFolder, FieldDef shown, IMethod pdp) EnsureIosNative(ModuleDefMD m, TypeDef cfg, string fallback = null)
{
    var cor = m.CorLibTypes;
    var pdp = (IMethod)cfg.Methods.Single(x => x.Name == "GetLocalAssetBundleUpdateDir").Body.Instructions[0].Operand;     // UnityEngine.Application::get_persistentDataPath
    var existing = cfg.Methods.SingleOrDefault(x => x.Name == "GetImportFolder");
    if (existing != null) return (existing, cfg.Fields.Single(f => f.Name == "IosShown"), pdp);

    var tString = cor.String;
    var fileT = cor.GetTypeRef("System.IO", "File");
    var strT = cor.GetTypeRef("System", "String");
    var excT = cor.GetTypeRef("System", "Exception");
    var exists = new MemberRefUser(m, "Exists", MethodSig.CreateStatic(cor.Boolean, tString), fileT);
    var readText = new MemberRefUser(m, "ReadAllText", MethodSig.CreateStatic(tString, tString), fileT);
    var concat = new MemberRefUser(m, "Concat", MethodSig.CreateStatic(tString, tString, tString), strT);
    var shown = new FieldDefUser("IosShown", new FieldSig(cor.Int32), FieldAttributes.Public | FieldAttributes.Static);
    cfg.Fields.Add(shown);

    var gf = new MethodDefUser("GetImportFolder", MethodSig.CreateStatic(tString), MethodAttributes.Public | MethodAttributes.Static | MethodAttributes.HideBySig);
    var body = new CilBody { InitLocals = true }; gf.Body = body;
    var res = new Local(tString); var pth = new Local(tString); body.Variables.Add(res); body.Variables.Add(pth);
    var il = body.Instructions;
    var start = Instruction.Create(OpCodes.Ldnull);
    var try2 = Instruction.Create(OpCodes.Call, pdp); var h2 = Instruction.Create(OpCodes.Pop);
    var end2 = Instruction.Create(OpCodes.Ldloc, res); var haveRes = Instruction.Create(OpCodes.Ldloc, res);
    var lv2 = Instruction.Create(OpCodes.Leave, (Instruction)null);
    il.Add(start); il.Add(Instruction.Create(OpCodes.Stloc, res));
    il.Add(try2); il.Add(Instruction.Create(OpCodes.Ldstr, "/BlackBeaconImport.path")); il.Add(Instruction.Create(OpCodes.Call, concat)); il.Add(Instruction.Create(OpCodes.Stloc, pth));
    il.Add(Instruction.Create(OpCodes.Ldloc, pth)); il.Add(Instruction.Create(OpCodes.Call, exists)); il.Add(Instruction.Create(OpCodes.Brfalse, lv2));
    il.Add(Instruction.Create(OpCodes.Ldloc, pth)); il.Add(Instruction.Create(OpCodes.Call, readText)); il.Add(Instruction.Create(OpCodes.Stloc, res)); il.Add(lv2); lv2.Operand = end2;
    il.Add(h2); il.Add(Instruction.Create(OpCodes.Leave, end2));
    il.Add(end2); il.Add(Instruction.Create(OpCodes.Brtrue, haveRes));
    if (fallback == null) { il.Add(Instruction.Create(OpCodes.Call, pdp)); il.Add(Instruction.Create(OpCodes.Ldstr, "/BlackBeaconImport/")); il.Add(Instruction.Create(OpCodes.Call, concat)); }
    else il.Add(Instruction.Create(OpCodes.Ldstr, fallback));
    il.Add(Instruction.Create(OpCodes.Stloc, res));
    il.Add(haveRes); il.Add(Instruction.Create(OpCodes.Ret));
    body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch) { TryStart = try2, TryEnd = h2, HandlerStart = h2, HandlerEnd = end2, CatchType = excT });
    body.UpdateInstructionOffsets();
    cfg.Methods.Add(gf);
    return (gf, shown, pdp);
}
