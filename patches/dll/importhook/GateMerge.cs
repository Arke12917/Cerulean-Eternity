using System;
using System.Collections.Generic;
using System.Linq;
using dnlib.DotNet;
using dnlib.DotNet.Emit;

// `importhook gate <in.dll> <out.dll> <ImportGate.dll>`: the import-folder rules (gate/ImportGate.cs, compiled to ImportGate.dll) are copied into GameUpdate.dll as the class
// Game.ImportGate, and five places of the updater call them (docs/client-patches/dll/index.md D15):
//   1. CheckUpdate.CheckIsStaging: the startup gate also holds while there is no usable import folder (ImportGate.Blocked), and the marker file says why (MarkerText).
//   2. CheckUpdate.DoCheckPatchUpdate: a file that is in the import folder with the manifest's size counts as needed (also a language file), so the updater's own download pipeline
//      (file:// copy, md5 check, progress) imports it whatever the local record says.
//   3. CheckUpdate DoUpdatePatch's per-file callback: after the verified copy is in update/, the import folder's copy is deleted (ImportGate.Done).
//   4. CheckUpdate.PromtError: the error text names the import folder (ImportGate.Hint).
// `importhook ceupdate <in.dll> <out.dll> <CeUpdate.dll>` copies the in-game updater (patches/dll/updater, compiled to CeUpdate.dll) the same way, as the class Game.CeUpdate, and calls its
// Step() at the head of CheckUpdate.CheckUpdateMd5: `if (!Step()) return false;`. Step() is called again on every pass until the update is decided, and returns true once the game may go on.
// The copy carries only plain IL over: every reference to the helper's three stub classes is mapped onto the real DLL member of the same name, every .NET base library reference onto
// this DLL's own mscorlib reference.
static class GateMerge
{
    // The assembly names a netstandard-built helper refers to for the base library.
    static readonly HashSet<string> CoreLibNames = new HashSet<string> { "netstandard", "mscorlib", "System.Runtime", "System.Private.CoreLib" };

    // The stub types of the helper, by full name; references to them go to the DLL's own type of that name.
    // The first three are the ones the import gate uses; the updater adds the dialog and quit calls of CheckUpdate.
    static readonly HashSet<string> StubTypes = new HashSet<string> { "Game.GameConfigs", "GameToLua.LoadDll", "GameToLua.MD5Helper", "GameToLua.CheckUpdate" };

    // Helper types that stand for a type the DLL already references (the updater's UnityAction): references go to the DLL's own TypeRef of that name.
    static readonly HashSet<string> RefStubs = new HashSet<string> { "UnityEngine.Events.UnityAction" };

    // Base library types that live in System.dll and not in mscorlib: references to them need the target's own "System" assembly reference.
    // Only DeflateStream (the updater's zlib reader); the import gate has none.
    static readonly HashSet<string> SystemDllTypes = new HashSet<string> { "System.IO.Compression.DeflateStream" };

    // The full name of the helper class being copied: "Game.ImportGate" for `gate`, "Game.CeUpdate" for `ceupdate`. It is both the helper's name and the copy's name.
    static string copiedName = "Game.ImportGate";

    // The type references the target already has, so a reference the helper needs is not made twice. Filled by the updater run only: the import gate's output is kept as it was.
    static List<TypeRef> targetRefs = new List<TypeRef>();

    static ModuleDef target = null!;
    static TypeDef newType = null!;
    static readonly Dictionary<MethodDef, MethodDef> methodMap = new Dictionary<MethodDef, MethodDef>();
    static readonly Dictionary<FieldDef, FieldDef> fieldMap = new Dictionary<FieldDef, FieldDef>();

    // The type reference to a base library type in the target's own corlib.
    static ITypeDefOrRef MapTypeRef(TypeRef tr)
    {
        var known = targetRefs.FirstOrDefault(r => r.FullName == tr.FullName);
        if (known != null) return known;
        var scope = tr.DefinitionAssembly;
        if (tr.ResolutionScope is TypeRef outer) return new TypeRefUser(target, tr.Namespace, tr.Name, (IResolutionScope)MapTypeRef(outer));
        if (scope == null || !CoreLibNames.Contains(scope.Name.String)) throw new Exception("helper refers to a type outside the base library: " + tr.FullName + " in " + scope?.Name);
        if (SystemDllTypes.Contains(tr.FullName))
            return new TypeRefUser(target, tr.Namespace, tr.Name, target.GetAssemblyRefs().First(a => a.Name == "System"));
        // the target's mscorlib reference is where System.Object lives
        var corlib = target.CorLibTypes.AssemblyRef;
        return new TypeRefUser(target, tr.Namespace, tr.Name, corlib);
    }

    // A helper type as the target's type: the copied class itself, a stub (the DLL's own type of that name), or a base library type.
    static ITypeDefOrRef MapType(ITypeDefOrRef t)
    {
        if (t is TypeDef td)
        {
            if (td.FullName == copiedName) return newType;
            if (RefStubs.Contains(td.FullName)) return targetRefs.First(r => r.FullName == td.FullName);
            if (StubTypes.Contains(td.FullName)) return target.Types.Single(x => x.FullName == td.FullName);
            throw new Exception("unexpected helper type " + td.FullName);
        }
        if (t is TypeRef tr) return MapTypeRef(tr);
        if (t is TypeSpec ts) return new TypeSpecUser(MapSig(ts.TypeSig));
        throw new Exception("unsupported type operand " + t.GetType().Name + " " + t.FullName);
    }

    // A helper type signature as a signature in the target.
    static TypeSig MapSig(TypeSig s)
    {
        if (s == null) return null!;
        switch (s)
        {
            case CorLibTypeSig c: return CorSig(c.ElementType);
            case SZArraySig sz: return new SZArraySig(MapSig(sz.Next));
            case ByRefSig br: return new ByRefSig(MapSig(br.Next));
            case ValueTypeSig vt: return new ValueTypeSig(MapType(vt.TypeDefOrRef));
            case ClassSig cs: return new ClassSig(MapType(cs.TypeDefOrRef));
            default: throw new Exception("unsupported signature " + s.GetType().Name + " " + s.FullName);
        }
    }

    // The target's own signature for a base library element type.
    static TypeSig CorSig(ElementType e)
    {
        var c = target.CorLibTypes;
        switch (e)
        {
            case ElementType.Void: return c.Void;
            case ElementType.Boolean: return c.Boolean;
            case ElementType.Char: return c.Char;
            case ElementType.I4: return c.Int32;
            case ElementType.I8: return c.Int64;
            case ElementType.I: return c.IntPtr;
            case ElementType.U1: return c.Byte;
            case ElementType.String: return c.String;
            case ElementType.Object: return c.Object;
            default: throw new Exception("corlib sig " + e);
        }
    }

    // A helper method signature as a signature in the target (calling convention kept).
    static MethodSig MapMethodSig(MethodSig m)
    {
        var r = new MethodSig(m.CallingConvention, m.GenParamCount, MapSig(m.RetType), m.Params.Select(MapSig).ToArray());
        return r;
    }

    // A helper field as the target's field: the copied class's own field, a stub's field, or a base library field.
    static IField MapField(IField f)
    {
        if (f is FieldDef fd)
        {
            if (fieldMap.TryGetValue(fd, out var own)) return own;
            var tt = (TypeDef)MapType(fd.DeclaringType);
            return tt.Fields.Single(x => x.Name == fd.Name);
        }
        if (f is MemberRef mr) return new MemberRefUser(target, mr.Name, new FieldSig(MapSig(mr.FieldSig.Type)), MapType(mr.Class as ITypeDefOrRef ?? throw new Exception("field class " + mr.Class)));
        throw new Exception("unsupported field operand " + f.GetType().Name);
    }

    // A helper method as the target's method: the copied class's own method, a stub's method (same name and parameter count), or a base library method.
    static IMethod MapMethod(IMethod m)
    {
        if (m is MethodDef md)
        {
            if (methodMap.TryGetValue(md, out var own)) return own;
            var mt = MapType(md.DeclaringType);
            if (mt is TypeRef) return new MemberRefUser(target, md.Name, MapMethodSig(md.MethodSig), mt);
            var tt = (TypeDef)mt;
            return tt.Methods.Single(x => x.Name == md.Name && x.MethodSig.Params.Count == md.MethodSig.Params.Count);
        }
        if (m is MemberRef mr)
        {
            var cls = mr.Class as ITypeDefOrRef ?? throw new Exception("method class " + mr.Class);
            return new MemberRefUser(target, mr.Name, MapMethodSig(mr.MethodSig), MapType(cls));
        }
        throw new Exception("unsupported method operand " + m.GetType().Name + " " + m.FullName);
    }

    // The copy of one method body.
    static void CopyBody(MethodDef from, MethodDef to)
    {
        var src = from.Body;
        var body = new CilBody { InitLocals = src.InitLocals, MaxStack = src.MaxStack };
        var locals = src.Variables.Select(v => new Local(MapSig(v.Type))).ToList();
        foreach (var l in locals) body.Variables.Add(l);
        var map = new Dictionary<Instruction, Instruction>();
        foreach (var i in src.Instructions) map[i] = new Instruction(i.OpCode);
        foreach (var i in src.Instructions)
        {
            var n = map[i];
            n.Operand = i.Operand switch
            {
                null => null,
                Instruction t => map[t],
                Instruction[] ts => ts.Select(t => map[t]).ToArray(),
                Local l => locals[l.Index],
                Parameter p => to.Parameters[p.Index],
                IMethod im => MapMethod(im),
                IField f => MapField(f),
                ITypeDefOrRef td => MapType(td),
                string or sbyte or byte or short or int or long or float or double => i.Operand,
                _ => throw new Exception("unsupported operand " + i.Operand.GetType().Name + " at " + i)
            };
            body.Instructions.Add(n);
        }
        foreach (var h in src.ExceptionHandlers)
            body.ExceptionHandlers.Add(new ExceptionHandler(h.HandlerType)
            {
                TryStart = map[h.TryStart], TryEnd = h.TryEnd == null ? null : map[h.TryEnd],
                HandlerStart = map[h.HandlerStart], HandlerEnd = h.HandlerEnd == null ? null : map[h.HandlerEnd],
                FilterStart = h.FilterStart == null ? null : map[h.FilterStart],
                CatchType = h.CatchType == null ? null : MapType(h.CatchType)
            });
        to.Body = body;
    }

    // Copies the helper class into the target and returns it.
    static TypeDef CopyType(ModuleDefMD helper)
    {
        var src = helper.Types.Single(t => t.FullName == copiedName);
        if (target.Types.Any(t => t.FullName == copiedName)) throw new Exception("already patched");
        newType = new TypeDefUser("Game", copiedName.Substring("Game.".Length), target.CorLibTypes.Object.TypeDefOrRef)
        { Attributes = TypeAttributes.Public | TypeAttributes.Abstract | TypeAttributes.Sealed | TypeAttributes.BeforeFieldInit };
        target.Types.Add(newType);
        foreach (var f in src.Fields)
        {
            var nf = new FieldDefUser(f.Name, new FieldSig(MapSig(f.FieldType)), f.Attributes);
            newType.Fields.Add(nf); fieldMap[f] = nf;
        }
        foreach (var m in src.Methods)
        {
            if (m.IsConstructor) continue;
            var nm = new MethodDefUser(m.Name, MapMethodSig(m.MethodSig), m.ImplAttributes, m.Attributes);
            newType.Methods.Add(nm); methodMap[m] = nm;
        }
        foreach (var m in src.Methods.Where(x => !x.IsConstructor)) CopyBody(m, methodMap[m]);
        // const fields (VerdictTicks) are literals: their values travel with the field
        foreach (var f in src.Fields.Where(x => x.IsLiteral)) fieldMap[f].Constant = f.Constant == null ? null : new ConstantUser(f.Constant.Value, f.Constant.Type);
        return newType;
    }

    // Inserts `code` before `at` and makes every branch and handler boundary that pointed at `at` point at the first inserted instruction.
    static void InsertBefore(CilBody body, Instruction at, params Instruction[] code)
    {
        int index = body.Instructions.IndexOf(at);
        for (int k = 0; k < code.Length; k++) body.Instructions.Insert(index + k, code[k]);
        foreach (var i in body.Instructions)
        {
            if (code.Contains(i)) continue;
            if (i.Operand == at) i.Operand = code[0];
            else if (i.Operand is Instruction[] sw) for (int k = 0; k < sw.Length; k++) if (sw[k] == at) sw[k] = code[0];
        }
        foreach (var h in body.ExceptionHandlers)
        {
            if (h.TryStart == at) h.TryStart = code[0];
            if (h.TryEnd == at) h.TryEnd = code[0];
            if (h.HandlerStart == at) h.HandlerStart = code[0];
            if (h.HandlerEnd == at) h.HandlerEnd = code[0];
            if (h.FilterStart == at) h.FilterStart = code[0];
        }
    }

    // The one method of a type (nested types included) that has this name; fails when there are none or several.
    static MethodDef FindMethod(ModuleDef mod, string typeFullName, string name)
    {
        return mod.GetTypes().Single(t => t.FullName == typeFullName).Methods.Single(m => m.Name == name);
    }

    // The patch of CheckIsStaging: the gate also holds without a usable folder, and the marker text says why.
    static void PatchCheckIsStaging(MethodDef check, MethodDef blocked, MethodDef marker)
    {
        var ins = check.Body.Instructions;
        var load = ins.Single(i => i.OpCode == OpCodes.Ldsfld && ((IField)i.Operand).Name == "AddressBundleMissing");
        load.OpCode = OpCodes.Call; load.Operand = blocked;
        var one = ins.Single(i => i.OpCode == OpCodes.Ldstr && (string)i.Operand == "1");
        one.OpCode = OpCodes.Call; one.Operand = marker;
    }

    // The patch of the needed-files loop (IL of `GameToLua.CheckUpdate/<DoCheckPatchUpdate>d__163::MoveNext`).
    // The loop tests `flag2` (the file is needed) and then splits on `Language`: ... ldloc flag2; brfalse END; ldloca kv; call get_Value; ldfld Language; call IsNullOrEmpty; brtrue BASE.
    // Before the flag test: present = ImportGate.Present(kv.Key, kv.Value.Size); if (present) flag2 = true.
    // Before the language test: if (present) goto BASE, so a language file that is in the folder is imported like any other file.
    static void PatchNeeded(MethodDef move, MethodDef presentM)
    {
        var body = move.Body;
        body.SimplifyMacros(move.Parameters);
        var ins = body.Instructions;
        var langGet = ins.First(i => i.OpCode == OpCodes.Ldfld && ((IField)i.Operand).FullName.EndsWith("HotUpdateVersion::Language"));
        int li = ins.IndexOf(langGet);
        var langStart = ins[li - 2];
        var brEnd = ins[li - 3];
        var ldFlag = ins[li - 4];
        var langBranch = ins[li + 2];
        if (ins[li - 1].OpCode != OpCodes.Call || langStart.OpCode != OpCodes.Ldloca || brEnd.OpCode != OpCodes.Brfalse || ldFlag.OpCode != OpCodes.Ldloc
            || ins[li + 1].OpCode != OpCodes.Call || langBranch.OpCode != OpCodes.Brtrue) throw new Exception("needed-loop shape not found");
        var flag = (Local)ldFlag.Operand;
        var kv = (Local)langStart.Operand;
        var getKey = ins.First(i => i.OpCode == OpCodes.Call && ((IMethod)i.Operand).Name == "get_Key" && ((IMethod)i.Operand).DeclaringType.FullName.StartsWith("System.Collections.Generic.KeyValuePair"));
        var getValue = (IMethod)ins[li - 1].Operand;
        var sizeField = (IField)ins.First(i => i.OpCode == OpCodes.Ldfld && ((IField)i.Operand).FullName.EndsWith("HotUpdateVersion::Size")).Operand;
        var present = new Local(target.CorLibTypes.Boolean); body.Variables.Add(present);
        var skip = Instruction.Create(OpCodes.Nop);
        InsertBefore(body, ldFlag,
            Instruction.Create(OpCodes.Ldloca, kv), Instruction.Create(OpCodes.Call, (IMethod)getKey.Operand),
            Instruction.Create(OpCodes.Ldloca, kv), Instruction.Create(OpCodes.Call, getValue), Instruction.Create(OpCodes.Ldfld, sizeField),
            Instruction.Create(OpCodes.Call, presentM), Instruction.Create(OpCodes.Stloc, present),
            Instruction.Create(OpCodes.Ldloc, present), Instruction.Create(OpCodes.Brfalse, skip),
            Instruction.Create(OpCodes.Ldc_I4_1), Instruction.Create(OpCodes.Stloc, flag), skip);
        InsertBefore(body, langStart, Instruction.Create(OpCodes.Ldloc, present), Instruction.Create(OpCodes.Brtrue, (Instruction)langBranch.Operand));
        body.OptimizeMacros(); body.OptimizeBranches(); body.UpdateInstructionOffsets();
    }

    // One instruction as text that does not depend on object identity (a branch target prints as its index in the body), to tell whether a body changed.
    static string Describe(Instruction i) => i.OpCode.Name + ":" + (i.Operand is IMethod m ? m.FullName : i.Operand is IField f ? f.FullName : i.Operand is Instruction || i.Operand is Instruction[] ? "->" : i.Operand is Local l ? "V" + l.Index : i.Operand);

    // Replaces the method bodies of the Game.ImportGate class that an earlier `gate` run copied into `mod` with the bodies of the helper's class of the same methods.
    // Nothing else changes: the class keeps its fields and methods, so the four places that call it stay as they are. Used to correct the rules of a DLL that is already patched
    // (the DLLs of the APKs, the served bundles and the IPA were built from different inputs, so running `gate` again on a clean DLL is not possible for all of them).
    // The helper must have exactly the fields and methods of the copy in `mod`.
    public static void Replace(ModuleDefMD mod, string helperPath, string dst)
    {
        target = mod;
        var helper = ModuleDefMD.Load(helperPath);
        var src = helper.Types.Single(t => t.FullName == "Game.ImportGate");
        newType = target.Types.Single(t => t.FullName == "Game.ImportGate");    // MapType maps the helper's class to this one
        var srcMethods = src.Methods.Where(m => !m.IsConstructor).ToList();
        var oldMethods = newType.Methods.Where(m => !m.IsConstructor).ToList();
        if (srcMethods.Count != oldMethods.Count || src.Fields.Count != newType.Fields.Count) throw new Exception("the helper and the copy in the DLL differ in their members");
        foreach (var f in src.Fields) fieldMap[f] = newType.Fields.Single(x => x.Name == f.Name);
        foreach (var m in srcMethods) methodMap[m] = oldMethods.Single(x => x.Name == m.Name && x.MethodSig.Params.Count == m.MethodSig.Params.Count);
        var changed = new List<string>();
        foreach (var m in srcMethods)
        {
            var before = string.Join(";", methodMap[m].Body.Instructions.Select(Describe));
            CopyBody(m, methodMap[m]);
            var after = string.Join(";", methodMap[m].Body.Instructions.Select(Describe));
            if (before != after) changed.Add(m.Name);
        }
        mod.Write(dst);
        Console.WriteLine("regate: bodies replaced in Game.ImportGate (" + srcMethods.Count + " methods, changed: " + string.Join(",", changed) + "); wrote " + dst);
    }

    // Runs the whole patch: copies the class and patches the four places.
    public static void Run(ModuleDefMD mod, string helperPath, string dst)
    {
        target = mod;
        var helper = ModuleDefMD.Load(helperPath);
        var type = CopyType(helper);
        var blocked = type.Methods.Single(m => m.Name == "Blocked");
        var marker = type.Methods.Single(m => m.Name == "MarkerText");
        var present = type.Methods.Single(m => m.Name == "Present");
        var done = type.Methods.Single(m => m.Name == "Done");
        var hint = type.Methods.Single(m => m.Name == "Hint");
        PatchCheckIsStaging(FindMethod(mod, "GameToLua.CheckUpdate", "CheckIsStaging"), blocked, marker);
        // the async state machine of DoCheckPatchUpdate: its class number differs between the builds (d__163 on iOS)
        var machine = mod.GetTypes().Single(t => t.FullName.StartsWith("GameToLua.CheckUpdate/<DoCheckPatchUpdate>d__"));
        PatchNeeded(machine.Methods.Single(m => m.Name == "MoveNext"), present);
        // the per-file callback: after the call of MoveFile, Done(filePath, downloadMd5)
        // the lambda of DoUpdatePatch that calls MoveFile (the per-file success callback; its number differs between the builds)
        var cbs = mod.GetTypes().Where(t => t.FullName == "GameToLua.CheckUpdate/<>c").SelectMany(t => t.Methods)
            .Where(m => m.Name.StartsWith("<DoUpdatePatch>b__") && m.HasBody && m.Body.Instructions.Any(i => i.OpCode == OpCodes.Call && ((IMethod)i.Operand).Name == "MoveFile")).ToList();
        var cb = cbs.Single();
        var mv = cb.Body.Instructions.Single(i => i.OpCode == OpCodes.Call && ((IMethod)i.Operand).Name == "MoveFile");
        int at = cb.Body.Instructions.IndexOf(mv) + 1;
        var doneCode = new[] { Instruction.Create(OpCodes.Ldarg_1), Instruction.Create(OpCodes.Ldarg_3), Instruction.Create(OpCodes.Call, done) };
        for (int k = 0; k < doneCode.Length; k++) cb.Body.Instructions.Insert(at + k, doneCode[k]);
        // PromtError: the text gets the folder hint
        var pe = FindMethod(mod, "GameToLua.CheckUpdate", "PromtError");
        var pins = pe.Body.Instructions;
        var gi = pins.First(i => i.OpCode == OpCodes.Call && ((IMethod)i.Operand).Name == "GetI18nStr");
        pins.Insert(pins.IndexOf(gi) + 1, Instruction.Create(OpCodes.Call, hint));
        foreach (var m in new[] { cb, pe }) { m.Body.OptimizeBranches(); m.Body.UpdateInstructionOffsets(); }
        mod.Write(dst);
        Console.WriteLine("gate: Game.ImportGate copied (" + type.Methods.Count + " methods), CheckIsStaging + DoCheckPatchUpdate + per-file callback + PromtError patched; wrote " + dst);
    }

    // Copies the in-game updater class into the target and gates the head of CheckUpdate.CheckUpdateMd5 on its Step(): `if (!Step()) return false;`.
    // The game's own check runs only after the updater has decided, and the same method is called again on the next pass until Step() lets it through.
    // CheckUpdate2 (a second class of the CN build with its own CheckUpdateMd5) is left alone: the game calls GameToLua.CheckUpdate.
    public static void RunUpdater(ModuleDefMD mod, string helperPath, string dst)
    {
        target = mod;
        copiedName = "Game.CeUpdate";
        targetRefs = mod.GetTypeRefs().ToList();
        var type = CopyType(ModuleDefMD.Load(helperPath));
        var step = type.Methods.Single(m => m.Name == "Step");
        var check = FindMethod(mod, "GameToLua.CheckUpdate", "CheckUpdateMd5");
        var first = check.Body.Instructions[0];
        InsertBefore(check.Body, first, Instruction.Create(OpCodes.Call, step), Instruction.Create(OpCodes.Brtrue, first), Instruction.Create(OpCodes.Ldc_I4_0), Instruction.Create(OpCodes.Ret));
        check.Body.OptimizeBranches();
        check.Body.UpdateInstructionOffsets();
        mod.Write(dst);
        Console.WriteLine("ceupdate: Game.CeUpdate copied (" + type.Methods.Count + " methods); Step() gates CheckUpdateMd5; wrote " + dst);
    }
}
