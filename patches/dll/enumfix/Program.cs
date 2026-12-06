// iOS: rewrites the generic instantiations over the enums GameAOT.SDKType and Game.LanguageType in GameUpdate.dll to the same instantiations over System.Int32.
// Why: the iOS app has no native code for Dictionary<SDKType, ...>, List<SDKType> and Dictionary<LanguageType, ...> (an enum as a generic argument needs its own
// AOT instantiation), and HybridCLR cannot run without it, so the app died when it loaded GameUpdate.dll. An enum is an int on the IL stack, so only the
// signatures change, no instruction does. System.Enum.TryParse<T> is left alone because it needs a real enum.
// Usage: dotnet enumfix.dll <in.dll> <out.dll>
using System;
using System.Linq;
using dnlib.DotNet;

string src = args[0], dst = args[1];

var mod = ModuleDefMD.Load(src);
var int32Sig = mod.CorLibTypes.Int32;
int patchedCount = 0;

bool IsTargetEnum(TypeSig sig) => sig != null && (sig.TypeName == "SDKType" || sig.TypeName == "LanguageType");

TypeSig RewriteArg(TypeSig sig)
{
    if (sig == null) return null;
    if (IsTargetEnum(sig)) { patchedCount++; return int32Sig; }
    return RewriteContainer(sig);
}

TypeSig RewriteContainer(TypeSig sig)
{
    if (sig == null) return null;
    if (sig is GenericInstSig gis)
    {
        var newArgs = gis.GenericArguments.Select(RewriteArg).ToList();
        bool changed = newArgs.Where((a, i) => !ReferenceEquals(a, gis.GenericArguments[i])).Any();
        if (changed) return new GenericInstSig((ClassOrValueTypeSig)gis.GenericType, newArgs);
        return sig;
    }
    if (sig is SZArraySig sz)
    {
        var next = RewriteArg(sz.Next);
        if (!ReferenceEquals(next, sz.Next)) return new SZArraySig(next);
        return sig;
    }
    if (sig is PtrSig ptr)
    {
        var next = RewriteArg(ptr.Next);
        if (!ReferenceEquals(next, ptr.Next)) return new PtrSig(next);
        return sig;
    }
    if (sig is ByRefSig br)
    {
        var next = RewriteArg(br.Next);
        if (!ReferenceEquals(next, br.Next)) return new ByRefSig(next);
        return sig;
    }
    return sig;
}

// 1. TypeSpec table rows (generic instantiations referenced from call sites / newobj / etc.)
int totalTypeSpecRows = (int)mod.Metadata.TablesStream.TypeSpecTable.Rows;
for (uint rid = 1; rid <= totalTypeSpecRows; rid++)
{
    var tsRow = mod.ResolveTypeSpec(rid);
    var oldSig = tsRow.TypeSig;
    var newSig = RewriteContainer(oldSig);
    if (!ReferenceEquals(newSig, oldSig))
    {
        Console.WriteLine($"TypeSpec[{rid}]: {oldSig} -> {newSig}");
        tsRow.TypeSig = newSig;
    }
}

// 1b. MethodSpec table rows (generic METHOD instantiations, e.g. GetValueOrDefault<LanguageType,LanguageType>)
int totalMethodSpecRows = (int)mod.Metadata.TablesStream.MethodSpecTable.Rows;
for (uint rid = 1; rid <= totalMethodSpecRows; rid++)
{
    var msRow = mod.ResolveMethodSpec(rid);
    var inst = msRow.Instantiation as GenericInstMethodSig;
    if (inst == null) continue;
    // Exclude System.Enum's own generic methods (TryParse<T>, Parse<T>, etc.) --
    // these require T to genuinely BE an enum (runtime-checked via reflection),
    // so swapping the type argument to Int32 would break semantics, not just AOT shape.
    if (msRow.Method.DeclaringType?.FullName == "System.Enum")
    {
        Console.WriteLine($"MethodSpec[{rid}] SKIPPED (System.Enum generic method, semantics-sensitive): {msRow.Method} [{string.Join(", ", inst.GenericArguments)}]");
        continue;
    }
    bool changed = false;
    var newArgs = inst.GenericArguments.Select(a =>
    {
        var newA = RewriteArg(a);
        if (!ReferenceEquals(newA, a)) changed = true;
        return newA;
    }).ToList();
    if (changed)
    {
        Console.WriteLine($"MethodSpec[{rid}] on {msRow.Method}: [{string.Join(", ", inst.GenericArguments)}] -> [{string.Join(", ", newArgs)}]");
        inst.GenericArguments.Clear();
        foreach (var a in newArgs) inst.GenericArguments.Add(a);
    }
}

// 2. Field signatures (the field's own declared storage type)
foreach (var type in mod.GetTypes())
{
    foreach (var field in type.Fields)
    {
        var oldSig = field.FieldSig.Type;
        var newSig = RewriteContainer(oldSig);
        if (!ReferenceEquals(newSig, oldSig))
        {
            Console.WriteLine($"Field {type.FullName}::{field.Name}: {oldSig} -> {newSig}");
            field.FieldSig.Type = newSig;
        }
    }
}

// 3. Method parameter / return signatures, and local variables in method bodies
foreach (var type in mod.GetTypes())
{
    foreach (var method in type.Methods)
    {
        if (method.Signature is MethodSig msig)
        {
            var newRet = RewriteContainer(msig.RetType);
            if (!ReferenceEquals(newRet, msig.RetType))
            {
                Console.WriteLine($"Method {type.FullName}::{method.Name} RetType: {msig.RetType} -> {newRet}");
                msig.RetType = newRet;
            }
            for (int i = 0; i < msig.Params.Count; i++)
            {
                var oldP = msig.Params[i];
                var newP = RewriteContainer(oldP);
                if (!ReferenceEquals(newP, oldP))
                {
                    Console.WriteLine($"Method {type.FullName}::{method.Name} Param[{i}]: {oldP} -> {newP}");
                    msig.Params[i] = newP;
                }
            }
        }
        if (method.HasBody)
        {
            foreach (var local in method.Body.Variables)
            {
                var oldL = local.Type;
                var newL = RewriteContainer(oldL);
                if (!ReferenceEquals(newL, oldL))
                {
                    Console.WriteLine($"Method {type.FullName}::{method.Name} Local[{local.Index}]: {oldL} -> {newL}");
                    local.Type = newL;
                }
            }
        }
    }
    foreach (var prop in type.Properties)
    {
        if (prop.PropertySig is PropertySig psig)
        {
            var newRet = RewriteContainer(psig.RetType);
            if (!ReferenceEquals(newRet, psig.RetType))
            {
                Console.WriteLine($"Property {type.FullName}::{prop.Name}: {psig.RetType} -> {newRet}");
                psig.RetType = newRet;
            }
        }
    }
}

Console.WriteLine($"Total leaf replacements (enum->int32 occurrences): {patchedCount}");

mod.Write(dst);
Console.WriteLine($"Wrote {dst}");
