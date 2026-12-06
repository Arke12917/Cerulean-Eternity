// CN Android: the download-screen movie. CheckUpdate.PlayMovie and SetUIVisibleWithMoviePlay start with `if (s_GameSDKType == 2) ...` (the Hive SDK).
// CN runs the TSI SDK (type 0), so the movie never played; this adds `|| s_GameSDKType == 0` to both. Written with Mono.Cecil.
// Usage: dotnet moviegate.dll <in.dll> <out.dll>
using Mono.Cecil;
using Mono.Cecil.Cil;

var srcPath = args[0];
var outPath = args[1];

var module = ModuleDefinition.ReadModule(srcPath, new ReaderParameters { ReadWrite = true });

TypeDefinition? checkUpdateType = null;
foreach (var type in module.Types)
{
    if (type.Name == "CheckUpdate") { checkUpdateType = type; break; }
    foreach (var nested in type.NestedTypes)
    {
        if (nested.Name == "CheckUpdate") { checkUpdateType = nested; break; }
    }
    if (checkUpdateType != null) break;
}
if (checkUpdateType == null) { Console.WriteLine("CheckUpdate type not found"); return; }

bool PatchSdkTypeGate(string methodName)
{
    MethodDefinition? method = null;
    foreach (var m in checkUpdateType!.Methods)
    {
        if (m.Name == methodName) { method = m; break; }
    }
    if (method == null) { Console.WriteLine(methodName + " not found"); return false; }

    var il = method.Body.GetILProcessor();
    var instructions = method.Body.Instructions;

    Console.WriteLine(methodName + " original IL:");
    foreach (var instr in instructions) Console.WriteLine("  " + instr.ToString());

    if (instructions.Count < 4 ||
        instructions[0].OpCode != OpCodes.Ldsfld ||
        instructions[1].OpCode != OpCodes.Ldc_I4_2 ||
        instructions[2].OpCode != OpCodes.Beq_S ||
        instructions[3].OpCode != OpCodes.Ret)
    {
        Console.WriteLine(methodName + ": UNEXPECTED IL SHAPE -- skipped, no changes made.");
        return false;
    }

    var sdkTypeField = (FieldReference)instructions[0].Operand;
    var branchTarget = (Instruction)instructions[2].Operand;
    var retInstruction = instructions[3];

    var newLdsfld = Instruction.Create(OpCodes.Ldsfld, sdkTypeField);
    var newLdc0 = Instruction.Create(OpCodes.Ldc_I4_0);
    var newBeq = Instruction.Create(OpCodes.Beq_S, branchTarget);

    il.InsertBefore(retInstruction, newLdsfld);
    il.InsertBefore(retInstruction, newLdc0);
    il.InsertBefore(retInstruction, newBeq);

    Console.WriteLine(methodName + ": patched OK (now also allows s_GameSDKType == 0 / TSISDK).");
    return true;
}

bool ok1 = PatchSdkTypeGate("PlayMovie");
bool ok2 = PatchSdkTypeGate("SetUIVisibleWithMoviePlay");

if (!ok1 || !ok2)
{
    Console.WriteLine("One or both patches did not apply -- NOT writing output file.");
    return;
}

module.Write(outPath);
Console.WriteLine("Wrote patched DLL -> " + outPath);
