using Game;
using System.Security.Cryptography;

// Test driver (not part of the updater).
// `ed25519 <pubhex> <msgfile> <sighex>` checks a signature.
// `filedelta <base> <delta>` applies a chunk delta and prints the md5.
string Md5(byte[] d) => Convert.ToHexString(MD5.HashData(d)).ToLower();
if (args[0] == "ed25519")
{
    var sw = System.Diagnostics.Stopwatch.StartNew();
    bool ok = CeUpdate.Ed25519Verify(Convert.FromHexString(args[1]), File.ReadAllBytes(args[2]), Convert.FromHexString(args[3]));
    Console.WriteLine((ok ? "valid" : "invalid") + " ms=" + sw.ElapsedMilliseconds);
}
else if (args[0] == "filedelta")
{
    byte[] r = CeUpdate.DeltaApply(File.ReadAllBytes(args[1]), File.ReadAllBytes(args[2]));
    Console.WriteLine("md5=" + Md5(r) + " size=" + r.Length);
}
else if (args[0] == "update")
{
    // update <gamedir> <importdir or -> <indexfile>: runs the updater's own check and apply code (private methods, reached by reflection) so a test can compare it with the Python reference.
    GameToLua.LoadDll.s_UpdateDir = args[1].TrimEnd('/', '\\') + "/";
    GameConfigs.TestFolder = args[2] == "-" ? null : args[2].TrimEnd('/', '\\') + "/";
    var flags = System.Reflection.BindingFlags.NonPublic | System.Reflection.BindingFlags.Static;
    try
    {
        typeof(CeUpdate).GetMethod("ParseIndex", flags).Invoke(null, new object[] { File.ReadAllText(args[3]) });
        bool pending = (bool)typeof(CeUpdate).GetMethod("Assess", flags).Invoke(null, null);
        if (pending) typeof(CeUpdate).GetMethod("ApplyWork", flags).Invoke(null, null);
        Console.WriteLine((pending ? "state=" + typeof(CeUpdate).GetField("state", flags).GetValue(null) + " " + typeof(CeUpdate).GetField("failure", flags).GetValue(null) : "nothing to do"));
    }
    catch (System.Reflection.TargetInvocationException e) { Console.WriteLine("FAILED " + e.InnerException.Message); }
}
