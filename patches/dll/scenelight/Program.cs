using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text;
using dnlib.DotNet;
using dnlib.DotNet.Emit;
using dnlib.IO;

// scenelight_patch: import the CN build's `SceneLight` type (the writer of the four
// *_FOR_SCENE globals that LightFxIdx 3's shaders read) into our hot-update
// Assembly-CSharp.dll, and audit what it drags in.
//
//   probe  <cn.dll> <target.dll>
//   patch  <cn.dll> <in.dll> <out.dll>
//   verify <dll>
//
// The DLL here is the TextAsset payload of 7e7a3c98bff5941d4742e962f0956d51.ab; writing it
// back into the bundle is done separately (ch8_dll_writeback.py style: TextAsset set_raw_data).

sealed class Log
{
    readonly StringBuilder sb = new StringBuilder();
    public void L(string s) { sb.AppendLine(s); }
    public void L() { sb.AppendLine(); }
    public string S() => sb.ToString();
}

static class Program
{
    const string TARGET_TYPE = "SceneLight";

    static int Main(string[] argv)
    {
        var log = new Log();
        try
        {
            var a = new List<string>(argv);
            // strip stray junk arguments the Windows shell can inject
            a = a.Where(x => x.Length > 0 && !x.StartsWith("<") && !x.Contains("\n")).ToList();
            string mode = a.Count > 0 ? a[0] : "";
            var rest = a.Skip(1).ToList();

            switch (mode)
            {
                case "probe":
                    Probe(log, Path.GetFullPath(rest[0]), Path.GetFullPath(rest[1]));
                    break;
                case "patch":
                    Patch(log, Path.GetFullPath(rest[0]), Path.GetFullPath(rest[1]), Path.GetFullPath(rest[2]));
                    break;
                case "verify":
                    Verify(log, Path.GetFullPath(rest[0]));
                    break;
                default:
                    log.L("usage: probe <cn.dll> <target.dll> | patch <cn.dll> <in.dll> <out.dll> | verify <dll>");
                    break;
            }
        }
        catch (Exception e)
        {
            log.L("!! " + e.GetType().Name + ": " + e.Message);
            log.L(e.StackTrace ?? "");
        }
        Console.Write(log.S());
        return 0;
    }

    static ModuleDefMD Load(string path, AssemblyResolver ar)
    {
        var m = ModuleDefMD.Load(path);
        ar.AddToCache(m);
        return m;
    }

    static AssemblyResolver MakeResolver(IEnumerable<string> dirs)
    {
        var ar = new AssemblyResolver();
        ar.EnableTypeDefCache = true;
        foreach (var d in dirs)
        {
            if (Directory.Exists(d)) ar.PreSearchPaths.Add(d);
        }
        return ar;
    }

    // ------------------------------------------------------------------ probe

    static void Probe(Log log, string cnPath, string tgtPath)
    {
        var dirs = new List<string> { Path.GetDirectoryName(cnPath) ?? "", Path.GetDirectoryName(tgtPath) ?? "" };
        var ar = MakeResolver(dirs);
        var ctx = new ModuleContext(ar);
        ar.DefaultModuleContext = ctx;

        var cn = Load(cnPath, ar);
        var tg = Load(tgtPath, ar);
        cn.Context = ctx;
        tg.Context = ctx;

        log.L("=== modules");
        foreach (var m in new[] { cn, tg })
        {
            log.L(string.Format("  {0}  name={1} types={2} mvid={3} kind={4} ILOnly={5} asmRefs={6} typeRefs={7} memberRefs={8} assembly={9}",
                Path.GetFileName(m.Location), m.Name, m.GetTypes().Count(), m.Mvid, m.Kind, m.IsILOnly,
                m.GetAssemblyRefs().Count(), m.GetTypeRefs().Count(), m.GetMemberRefs().Count(),
                m.Assembly == null ? "(none)" : m.Assembly.Name));
        }

        log.L();
        log.L("=== AssemblyRefs  (cn -> target)");
        var ca = cn.GetAssemblyRefs();
        var ta = new List<AssemblyRef>(tg.GetAssemblyRefs());
        foreach (var r in ca)
        {
            var twin = ta.FirstOrDefault(x => (string)x.Name == (string)r.Name);
            log.L(string.Format("  {0,-40} cn vt={1} pkt={2}   {3}",
                r.Name, r.Version, Hex(r.PublicKeyOrToken == null ? null : r.PublicKeyOrToken.Data),
                twin == null ? "ABSENT IN TARGET" : ("target vt=" + twin.Version + " pkt=" + Hex(twin.PublicKeyOrToken == null ? null : twin.PublicKeyOrToken.Data))));
        }
        foreach (var r in ta)
            if (!ca.Any(x => (string)x.Name == (string)r.Name)) log.L("  only in target: " + r.Name);

        var cnSL = cn.GetTypes().FirstOrDefault(t => (string)t.Name == TARGET_TYPE && (string)t.Namespace == "");
        var tgSL = tg.GetTypes().FirstOrDefault(t => (string)t.Name == TARGET_TYPE && (string)t.Namespace == "");
        log.L();
        log.L(string.Format("=== SceneLight: cn={0} target={1}", cnSL == null ? "MISSING" : "present", tgSL == null ? "absent" : "PRESENT"));
        if (cnSL == null) return;

        log.L();
        log.L("=== SceneLight type " + cnSL.FullName);
        log.L("  base: " + Full(cnSL.BaseType) + "   attrs=" + cnSL.Attributes + "  layout=" + cnSL.Layout +
              "  classSize=" + cnSL.ClassSize + " packing=" + cnSL.PackingSize);
        log.L("  interfaces: " + string.Join(", ", cnSL.Interfaces.Select(i => Full(i.Interface))));
        log.L("  genericParams: " + cnSL.GenericParameters.Count + "  nested: " + string.Join(", ", cnSL.NestedTypes.Select(n => n.FullName)));
        log.L("  customAttributes: " + (cnSL.HasCustomAttributes
            ? string.Join(", ", cnSL.CustomAttributes.Select(x => x.TypeFullName)) : "(none)"));
        log.L("  events: " + (cnSL.HasEvents ? string.Join(", ", cnSL.Events.Select(e2 => e2.Name)) : "(none)"));

        log.L();
        log.L("  fields:");
        foreach (var f in cnSL.Fields)
        {
            log.L(string.Format("    {0,-26} {1,-46} attrs={2} const={3} initVal={4} marshal={5} ca={6}",
                f.Name, f.FieldType == null ? "?" : f.FieldType.FullName, f.Attributes,
                f.HasConstant ? (f.Constant == null ? "null" : f.Constant.Value + " (" + f.Constant.Type + ")") : "-",
                f.HasFieldRVA ? f.InitialValue.Length + "B" : "-",
                f.HasMarshalType ? f.MarshalType.NativeType.ToString() : "-",
                f.HasCustomAttributes ? string.Join("|", f.CustomAttributes.Select(x => x.TypeFullName)) : "-"));
        }

        log.L();
        log.L("  properties:");
        foreach (var p in cnSL.Properties)
            log.L(string.Format("    {0} sig={1} get={2} set={3} attrs={4}", p.Name, p.PropertySig,
                p.GetMethod == null ? "-" : (string)p.GetMethod.Name, p.SetMethod == null ? "-" : (string)p.SetMethod.Name, p.Attributes));

        log.L();
        log.L("  methods:");
        foreach (var m in cnSL.Methods)
        {
            var sig = m.MethodSig;
            log.L(string.Format("    {0}  attrs={1} impl={2} hasThis={3} ret={4} gen={5}",
                m.Name, m.Attributes, m.ImplAttributes, sig.HasThis, sig.RetType.FullName, sig.GenParamCount));
            log.L("       params: " + string.Join(", ", m.Parameters.Select(p => p.Type.FullName + " " + p.Name + "[idx" + p.Index + "/sig" + p.MethodSigIndex + "]")));
            var b = m.Body;
            if (b == null) { log.L("       (no body; RVA=" + m.RVA + " codeType=" + m.CodeType + ")"); continue; }
            int codeSize = b.Instructions.Count == 0 ? 0 : (int)b.Instructions[b.Instructions.Count - 1].Offset + b.Instructions[b.Instructions.Count - 1].GetSize();
            log.L(string.Format("       body: maxStack={0} initLocals={1} locals={2} instrs={3} EHs={4} codeSize~{5}",
                b.MaxStack, b.InitLocals, b.Variables.Count, b.Instructions.Count, b.ExceptionHandlers.Count, codeSize));
            foreach (var v in b.Variables) log.L("         loc " + v.Index + ": " + v.Type.FullName);
            foreach (var eh in b.ExceptionHandlers)
                log.L("         EH " + eh.HandlerType + " try=[" + Off(eh.TryStart) + "," + Off(eh.TryEnd) + "] handler=[" + Off(eh.HandlerStart) + "," + Off(eh.HandlerEnd) + "]" +
                      (eh.FilterStart == null ? "" : " filter@" + Off(eh.FilterStart)) + (eh.CatchType == null ? "" : " catch=" + Full(eh.CatchType)));
            foreach (var ins in b.Instructions)
                log.L("         IL_" + ins.Offset.ToString("X3") + "  " + ins.OpCode.Name + "  " + Operand(ins) + "   [" + (ins.Operand == null ? "-" : ins.Operand.GetType().Name) + "]");
            log.L("       customAttributes: " + (m.HasCustomAttributes ? string.Join(", ", m.CustomAttributes.Select(x => x.TypeFullName)) : "(none)"));
        }

        // who uses SceneLight in CN  -> do we need to import callers too?
        log.L();
        log.L("=== CN types/methods referencing SceneLight (besides itself)");
        foreach (var t in cn.GetTypes())
        {
            if (t == cnSL) continue;
            var hits = new List<string>();
            if (Full(t.BaseType) == TARGET_TYPE) hits.Add("base type");
            foreach (var f in t.Fields) if (FRef(f.FieldType)) hits.Add("field " + f.Name);
            foreach (var m in t.Methods)
            {
                if (m.Body == null) continue;
                foreach (var ins in m.Body.Instructions)
                {
                    var o = ins.Operand;
                    if (o is ITypeDefOrRef td && (string)td.Name == TARGET_TYPE) { hits.Add("il in " + m.Name + ": " + ins.OpCode.Name); break; }
                    if (o is IField fl && fl.DeclaringType != null && (string)fl.DeclaringType.Name == TARGET_TYPE) { hits.Add("il in " + m.Name + ": fld " + fl.Name); break; }
                    if (o is IMethod im && im.DeclaringType != null && (string)im.DeclaringType.Name == TARGET_TYPE) { hits.Add("il in " + m.Name + ": call " + im.Name); break; }
                }
            }
            if (hits.Count > 0) log.L("  " + t.FullName + " -> " + string.Join("; ", hits));
        }
        bool FRef(TypeSig sig) { var x = SigTD(sig); return x != null && (string)x.Name == TARGET_TYPE; }

        // tokens the imported IL will need in the target module
        log.L();
        log.L("=== external tokens used by SceneLight IL, and whether target already has them");
        var needType = new SortedSet<string>();
        var needMember = new SortedSet<string>();
        foreach (var m in cnSL.Methods)
        {
            if (m.Body == null) continue;
            foreach (var ins in m.Body.Instructions)
            {
                var o = ins.Operand;
                if (o is ITypeDefOrRef td)
                {
                    if (td is TypeDef outer && outer != cnSL) needType.Add("!!! defined in CN assembly: " + outer.FullName + "  (a compiler-generated closure or nested type -- must be imported too)");
                    else needType.Add(Full(td));
                }
                else if (o is IField fl) needMember.Add("F " + Full(fl.DeclaringType) + "::" + fl.Name);
                else if (o is IMethod im && !(im is MethodDef)) needMember.Add("M " + Full(im.DeclaringType) + "::" + im.Name);
                else if (o is IMethod im2 && im2 is MethodDef mdef && mdef.DeclaringType != cnSL) needMember.Add("M !!! defined in CN assembly: " + mdef.DeclaringType.FullName + "::" + mdef.Name + "  (must be imported too)");
            }
        }
        foreach (var f in cnSL.Fields) { var x = SigTD(f.FieldType); if (x != null) needType.Add(Full(x)); }
        if (cnSL.BaseType != null) needType.Add(Full(cnSL.BaseType));
        foreach (var m in cnSL.Methods) { foreach (var p in m.Parameters) { var x = SigTD(p.Type); if (x != null) needType.Add(Full(x)); } var rr = SigTD(m.MethodSig.RetType); if (rr != null) needType.Add(Full(rr)); if (m.Body != null) foreach (var v in m.Body.Variables) { var x2 = SigTD(v.Type); if (x2 != null) needType.Add(Full(x2)); } }
        var tgTypeNames = new HashSet<string>(tg.GetTypeRefs().Select(x => (string)x.Namespace + "." + (string)x.Name).Concat(tg.GetTypes().Select(x => x.FullName)));
        var tgMemberNames = new HashSet<string>(tg.GetMemberRefs().Select(x => (x.Class is TypeRef tr ? (string)tr.Namespace + "." + (string)tr.Name : "?") + "::" + (string)x.Name));
        foreach (var s in needType) log.L("  type   " + s + (tgTypeNames.Contains(s) ? "   OK in target" : "   *** NOT in target ***"));
        foreach (var s in needMember) log.L("  member " + s + (tgMemberNames.Contains(s) ? "   OK in target" : "   *** NOT in target (importer will add) ***"));

        log.L();
        log.L("=== target D3 sanity (the login patches must still be there after any rewrite)");
        foreach (var t in tg.GetTypes())
            foreach (var m in t.Methods)
            {
                string n = m.Name;
                if (n.Contains("<Login>b__") || n.Contains("<StartLoginFlow>b__"))
                    log.L(string.Format("  {0}.{1}  instrs={2} maxStack={3} attrs={4}", t.FullName, n,
                        m.Body == null ? -1 : m.Body.Instructions.Count, m.Body == null ? (ushort)0 : m.Body.MaxStack, m.Attributes));
            }
    }

    static ITypeDefOrRef SigTD(TypeSig s)
    {
        while (s != null && s.Next != null) s = s.Next;
        if (s is TypeDefOrRefSig tor) return tor.TypeDefOrRef;
        return null;
    }

    static string Off(Instruction i) => i == null ? "-" : i.Offset.ToString("X3");
    static string Hex(byte[] b) => b == null ? "-" : "len" + b.Length;
    static bool Same(TypeSig a, TypeSig b) => a == null ? b == null : a.FullName == b.FullName;

    static string Full(ITypeDefOrRef t)
    {
        if (t == null) return "(null)";
        var tr = t as TypeRef;
        if (tr != null) return (string)tr.Namespace + "." + (string)tr.Name;
        return t.Name;
    }
    static string Full(TypeSig s)
    {
        if (s == null) return "(null)";
        var x = SigTD(s);
        return x == null ? s.FullName : Full(x);
    }

    static string Operand(Instruction ins)
    {
        var o = ins.Operand;
        if (o == null) return "";
        if (o is ITypeDefOrRef td) return Full(td);
        if (o is IField fl) return Full(fl.DeclaringType) + "::" + fl.Name;
        if (o is IMethod im) return Full(im.DeclaringType) + "::" + im.Name;
        if (o is Local lc) return "loc " + lc.Index;
        if (o is Parameter p) return "arg " + p.Index;
        if (o is Instruction t2) return "IL_" + t2.Offset.ToString("X3");
        return o.ToString();
    }

    // ------------------------------------------------------------------ patch

    static void Patch(Log log, string cnPath, string inPath, string outPath)
    {
        var dirs = new List<string> { Path.GetDirectoryName(cnPath) ?? "", Path.GetDirectoryName(inPath) ?? "" };
        var ar = MakeResolver(dirs);
        var ctx = new ModuleContext(ar);
        ar.DefaultModuleContext = ctx;
        var cn = Load(cnPath, ar);
        var tg = Load(inPath, ar);
        cn.Context = ctx; tg.Context = ctx;

        var src = cn.GetTypes().FirstOrDefault(t => (string)t.Name == TARGET_TYPE && (string)t.Namespace == "");
        if (src == null) { log.L("!! no SceneLight in " + cnPath); return; }
        if (tg.GetTypes().Any(t => (string)t.Name == TARGET_TYPE && (string)t.Namespace == ""))
        {
            log.L("== target already has SceneLight; writing nothing");
            File.Copy(inPath, outPath, true);
            return;
        }

        var imp = new Importer(tg);
        var newType = new TypeDefUser(src.Namespace, src.Name, imp.Import(src.BaseType));
        newType.Attributes = src.Attributes;

        if (src.HasClassLayout)
            newType.ClassLayout = new ClassLayoutUser(src.PackingSize, src.ClassSize);

        foreach (var ii in src.Interfaces)
            newType.Interfaces.Add(new InterfaceImplUser(imp.Import(ii.Interface)));

        // fields
        var fdMap = new Dictionary<FieldDef, FieldDef>();
        foreach (var f in src.Fields)
        {
            var nf = new FieldDefUser(f.Name, new FieldSig(imp.Import(f.FieldType)), f.Attributes);
            if (f.HasConstant) nf.Constant = f.Constant;
            if (f.HasFieldRVA) nf.InitialValue = f.InitialValue;
            if (f.FieldOffset.HasValue) nf.FieldOffset = f.FieldOffset;
            if (f.HasMarshalType) nf.MarshalType = f.MarshalType;
            if (f.HasCustomAttributes) log.L("  note: skipped custom attribute(s) on field " + f.Name + ": " + string.Join(",", f.CustomAttributes.Select(x => x.TypeFullName)));
            newType.Fields.Add(nf);
            fdMap[f] = nf;
        }

        // methods (two passes so instruction branches can be mapped)
        var mdMap = new Dictionary<MethodDef, MethodDef>();
        foreach (var m in src.Methods)
        {
            var sig = (MethodSig)imp.Import(m.MethodSig);
            var nm = new MethodDefUser(m.Name, sig, m.ImplAttributes, m.Attributes);
            foreach (var gp in m.GenericParameters)
            {
                var ngp = new GenericParamUser(gp.Number, gp.Flags, gp.Name);
                nm.GenericParameters.Add(ngp);
                foreach (var c in gp.GenericParamConstraints)
                    ngp.GenericParamConstraints.Add(new GenericParamConstraintUser(imp.Import(c.Constraint)));
            }
            foreach (var ov in m.Overrides)
                nm.Overrides.Add(new MethodOverride((IMethodDefOrRef)imp.Import(ov.MethodBody), (IMethodDefOrRef)imp.Import(ov.MethodDeclaration)));
            if (m.HasCustomAttributes) log.L("  note: skipped custom attribute(s) on method " + m.Name + ": " + string.Join(",", m.CustomAttributes.Select(x => x.TypeFullName)));
            newType.Methods.Add(nm);
            mdMap[m] = nm;
        }
        foreach (var kv in mdMap)
        {
            var src2 = kv.Key; var dst = kv.Value;
            var b = src2.Body;
            if (b == null) continue;
            var nb = new CilBody();
            nb.InitLocals = b.InitLocals;
            nb.MaxStack = b.MaxStack;
            nb.KeepOldMaxStack = b.KeepOldMaxStack;
            var lmap = new Dictionary<int, Local>();
            foreach (var v in b.Variables) { var nv = new Local(imp.Import(v.Type)); nb.Variables.Add(nv); lmap[v.Index] = nv; }

            var imap = new Dictionary<Instruction, Instruction>();
            foreach (var ins in b.Instructions) imap[ins] = new Instruction(ins.OpCode);
            foreach (var ins in b.Instructions)
            {
                var ni = imap[ins];
                var o = ins.Operand;
                if (o == null) { }
                else if (o is Instruction t2) ni.Operand = imap[t2];
                else if (o is IList<Instruction> tl) ni.Operand = tl.Select(x => imap[x]).ToList();
                else if (o is Local lc) ni.Operand = lmap[lc.Index];
                else if (o is Parameter p) ni.Operand = new Parameter(p.Index, p.MethodSigIndex, imp.Import(p.Type));
                else if (o is ITypeDefOrRef td) ni.Operand = imp.Import(td);
                else if (o is IField fl)
                {
                    var fdef = fl as FieldDef;
                    if (fdef != null && fdef.DeclaringType == src2.DeclaringType && fdMap.TryGetValue(fdef, out var f2)) ni.Operand = f2;
                    else ni.Operand = imp.Import(fl);
                }
                else if (o is IMethod im)
                {
                    var md = im as MethodDef;
                    if (md != null && md.DeclaringType == src) ni.Operand = mdMap.TryGetValue(md, out var m2) ? (IMethod)m2 : imp.Import(md);
                    else ni.Operand = imp.Import(im);
                }
                else if (o is string s) ni.Operand = s;
                else if (o is int i32) ni.Operand = i32;
                else if (o is long i64) ni.Operand = i64;
                else if (o is float f32) ni.Operand = f32;
                else if (o is double f64) ni.Operand = f64;
                else if (o is byte by) ni.Operand = by;
                else if (o is sbyte sb2) ni.Operand = sb2;
                else throw new Exception("unhandled operand type " + o.GetType().FullName + " in " + src2.Name);
                nb.Instructions.Add(ni);
            }
            foreach (var eh in b.ExceptionHandlers)
            {
                var ne = new ExceptionHandler(eh.HandlerType);
                ne.TryStart = Map(imap, eh.TryStart); ne.TryEnd = Map(imap, eh.TryEnd);
                ne.HandlerStart = Map(imap, eh.HandlerStart); ne.HandlerEnd = Map(imap, eh.HandlerEnd);
                ne.FilterStart = Map(imap, eh.FilterStart);
                if (eh.CatchType != null) ne.CatchType = (ITypeDefOrRef)imp.Import(eh.CatchType);
                nb.ExceptionHandlers.Add(ne);
            }
            nb.SimplifyBranches();
            nb.OptimizeBranches();
            nb.UpdateInstructionOffsets();
            dst.Body = nb;
            log.L(string.Format("  body {0}: instrs {1} locals {2} EHs {3} maxStack {4}", dst.Name, nb.Instructions.Count, nb.Variables.Count, nb.ExceptionHandlers.Count, nb.MaxStack));
        }

        // properties / events
        foreach (var p in src.Properties)
        {
            var np = new PropertyDefUser(p.Name, (PropertySig)imp.Import(p.PropertySig), p.Attributes);
            if (p.GetMethod != null) np.GetMethod = mdMap[p.GetMethod];
            if (p.SetMethod != null) np.SetMethod = mdMap[p.SetMethod];
            foreach (var om in p.OtherMethods) np.OtherMethods.Add(mdMap[om]);
            newType.Properties.Add(np);
        }
        foreach (var e in src.Events)
        {
            var ne = new EventDefUser(e.Name, imp.Import(e.EventType), e.Attributes);
            if (e.AddMethod != null) ne.AddMethod = mdMap[e.AddMethod];
            if (e.RemoveMethod != null) ne.RemoveMethod = mdMap[e.RemoveMethod];
            if (e.InvokeMethod != null) ne.InvokeMethod = mdMap[e.InvokeMethod];
            foreach (var om in e.OtherMethods) ne.OtherMethods.Add(mdMap[om]);
            newType.Events.Add(ne);
        }

        tg.AddAsNonNestedType(newType);
        tg.UpdateRowId(newType);
        tg.ResetTypeDefFindCache();

        // assembly refs: the importer may have added a duplicate row for an assembly the
        // target already references -> collapse to the target's original row
        var refs = new List<AssemblyRef>(tg.GetAssemblyRefs());
        foreach (var g in refs.GroupBy(r => (string)r.Name).Where(g2 => g2.Count() > 1))
        {
            var keep = g.OrderBy(r => r.Rid).First();
            log.L("  duplicate AssemblyRef rows for " + g.Key + " (" + string.Join(" / ", g.Select(r => "rid" + r.Rid + " vt" + r.Version)) + ") -> keeping rid" + keep.Rid);
            foreach (var r in g.Where(r => r != keep))
            {
                foreach (var tr in tg.GetTypeRefs().Where(x => x.ResolutionScope == r).ToList())
                    tr.ResolutionScope = keep;
                foreach (var mr in tg.GetMemberRefs().Where(x => x.Class is TypeRef tr2 && tr2.ResolutionScope == r).ToList()) { }
                log.L("    dropped row rid" + r.Rid);
            }
        }

        var opts = new dnlib.DotNet.Writer.ModuleWriterOptions(tg);
        tg.Write(outPath, opts);

        var fi = new FileInfo(outPath);
        log.L(string.Format("== wrote {0}  {1} bytes (input {2}, delta {3})", outPath, fi.Length, new FileInfo(inPath).Length, fi.Length - new FileInfo(inPath).Length));
        log.L("   md5=" + Md5(fi.FullName) + "   (input md5=" + Md5(inPath) + ")");
    }

    static Instruction Map(Dictionary<Instruction, Instruction> m, Instruction i) => i == null ? null : m[i];

    static string Md5(string path)
    {
        using var f = File.OpenRead(path);
        return BitConverter.ToString(System.Security.Cryptography.MD5.Create().ComputeHash(f)).Replace("-", "");
    }

    // ------------------------------------------------------------------ verify

    static void Verify(Log log, string path)
    {
        var tg = ModuleDefMD.Load(path);
        var sl = tg.GetTypes().FirstOrDefault(t => (string)t.Name == TARGET_TYPE && (string)t.Namespace == "");
        log.L("module name=" + tg.Name + " types=" + tg.GetTypes().Count() + " mvid=" + tg.Mvid + " ILOnly=" + tg.IsILOnly);
        log.L("SceneLight: " + (sl == null ? "MISSING" : "present, base=" + Full(sl.BaseType)));
        if (sl != null)
        {
            log.L("  fields: " + string.Join(", ", sl.Fields.Select(f => f.Name + ":" + f.FieldType.FullName)));
            foreach (var m in sl.Methods)
            {
                var strs = m.Body == null ? new List<string>() : m.Body.Instructions.Where(i => i.Operand is string).Select(i => "\"" + i.Operand + "\"").ToList();
                var calls = m.Body == null ? new List<string>() : m.Body.Instructions.Where(i => i.OpCode.Code == Code.Call && i.Operand is IMethod).Select(i => Full(((IMethod)i.Operand).DeclaringType) + "::" + ((IMethod)i.Operand).Name).ToList();
                log.L(string.Format("  {0,-22} instrs={1} locals={2} strings={3}", m.Name, m.Body == null ? -1 : m.Body.Instructions.Count, m.Body == null ? 0 : m.Body.Variables.Count, string.Join(" ", strs)));
                if (calls.Count > 0) log.L("      calls: " + string.Join(", ", calls));
            }
        }
        log.L();
        log.L("D3 login closures:");
        foreach (var t in tg.GetTypes())
            foreach (var m in t.Methods)
                if (m.Name.Contains("<Login>b__") || m.Name.Contains("<StartLoginFlow>b__"))
                {
                    var first = m.Body == null ? "(no body)" : string.Join(" ", m.Body.Instructions.Take(8).Select(i => i.OpCode.Name + (i.Operand == null ? "" : " " + Operand(i))));
                    log.L(string.Format("  {0}.{1} instrs={2} maxStack={3}  first: {4}", t.FullName, m.Name, m.Body == null ? -1 : m.Body.Instructions.Count, m.Body == null ? (ushort)0 : m.Body.MaxStack, first));
                }
    }
}
