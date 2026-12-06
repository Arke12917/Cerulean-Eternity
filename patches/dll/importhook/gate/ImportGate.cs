using System;
using System.IO;
using GameToLua;

// The import-folder rules of the game updater (docs/client-patches/dll/index.md D15).
// This file is compiled on its own and `importhook gate` COPIES the class Game.ImportGate into GameUpdate.dll (IL, no source).
// The three stub classes below stand for members of the DLL itself; the copy tool maps every reference to them onto the real members by name.
// Only the plain .NET base library may be used here (no generics, no lambdas, no LINQ, no Unity types): the copy tool carries nothing else over.

namespace Game
{
    // Stub of Game.GameConfigs: the real one has the import folder and the flag that the address bundle is missing.
    public static class GameConfigs
    {
        public static bool AddressBundleMissing;
        public static string TestFolder;    // only for the test program: the stub's answer
        public static string GetImportFolder() { return TestFolder; }
    }
}

namespace GameToLua
{
    // Stub of GameToLua.LoadDll: s_UpdateDir is the folder of the game's own update files (with a trailing slash).
    public static class LoadDll
    {
        public static string s_UpdateDir;
    }

    // Stub of GameToLua.MD5Helper: ComputeFileHash is the md5 of a file, read from the stream (upper or lower case hex).
    public static class MD5Helper
    {
        public static string ComputeFileHash(string path)
        {
            using (var md5 = System.Security.Cryptography.MD5.Create())
            using (var stream = File.OpenRead(path)) return BitConverter.ToString(md5.ComputeHash(stream)).Replace("-", "");
        }
    }
}

namespace Game
{
    // The rules for the folder the player's installer files are read from.
    public static class ImportGate
    {
        // How many files in the folder carry the name of a game file but have another size.
        public static int Mismatched;

        // The folder and the verdict of the last check, so the per-frame and per-file callers do not touch the disk every time.
        private static string cachedFolder;
        private static bool cachedUsable;
        private static long cachedAt;

        // How long a verdict stays valid, in 100-nanosecond ticks (one second).
        private const long VerdictTicks = 10000000L;

        // The marker text for the native picker: "1" when the address bundle is missing (the folder must hold it), "2" when only the folder is unusable.
        public static string MarkerText()
        {
            return GameConfigs.AddressBundleMissing ? "1" : "2";
        }

        // True while the updater must stop at its startup gate: the address bundle is missing, or there is no usable import folder.
        public static bool Blocked()
        {
            return GameConfigs.AddressBundleMissing || !Usable();
        }

        // The import folder with a trailing slash, or null when none is set.
        private static string Folder()
        {
            string folder = null;
            try { folder = GameConfigs.GetImportFolder(); }
            catch (Exception) { return null; }
            if (string.IsNullOrEmpty(folder)) return null;
            return folder.EndsWith("/") ? folder : folder + "/";
        }

        // A path in one comparable form: forward slashes, no trailing slash, no /private prefix (iOS shows /var and /private/var for one place).
        private static string Norm(string path)
        {
            string p = path.Replace('\\', '/');
            while (p.Length > 1 && p.EndsWith("/")) p = p.Substring(0, p.Length - 1);
            if (p.StartsWith("/private/")) p = p.Substring(8);
            return p;
        }

        // True when the folder is the game's own update folder, one inside it, or one that contains it (the app's Documents, Library or container).
        private static bool Overlaps(string folder, string updateDir)
        {
            if (string.IsNullOrEmpty(updateDir)) return false;
            string a = Norm(folder), b = Norm(updateDir);
            if (a.Length == 0 || a == "/") return true;
            return string.Equals(a, b, StringComparison.OrdinalIgnoreCase)
                || b.StartsWith(a + "/", StringComparison.OrdinalIgnoreCase)
                || a.StartsWith(b + "/", StringComparison.OrdinalIgnoreCase);
        }

        // True when the import folder exists, can be listed and is not the game's own data.
        // The verdict is kept for a second, counted from the end of the check.
        // A folder that was listed once is not listed again while it exists: the installer's folder holds about 20,000 files and listing it takes seconds on Android's shared storage (3.7 s measured),
        // and the updater asks this once per manifest entry, so a listing per question (the verdict was already older than a second when the listing ended) never finished the check.
        public static bool Usable()
        {
            long now = DateTime.UtcNow.Ticks;
            if (now - cachedAt < VerdictTicks && now >= cachedAt) return cachedUsable;
            string folder = Folder();
            bool ok = false;
            try
            {
                if (folder != null && Directory.Exists(folder))
                {
                    bool listedBefore = cachedUsable && cachedFolder == folder;
                    if (!listedBefore) Directory.GetFileSystemEntries(folder);
                    ok = !Overlaps(folder, LoadDll.s_UpdateDir);
                }
            }
            catch (Exception) { ok = false; }
            cachedFolder = folder;
            cachedUsable = ok;
            cachedAt = DateTime.UtcNow.Ticks;
            return ok;
        }

        // True when the folder holds a file called `name` of exactly `size` bytes: the updater then takes that file instead of downloading it.
        // A file with the name but another size is counted in Mismatched and left alone.
        public static bool Present(string name, long size)
        {
            try
            {
                if (!Usable() || cachedFolder == null) return false;
                string path = cachedFolder + name;
                if (!File.Exists(path)) return false;
                if (new FileInfo(path).Length == size) return true;
                Mismatched++;
                return false;
            }
            catch (Exception) { return false; }
        }

        // Called when the updater has moved a verified copy of `name` into the update folder: the file in the import folder is deleted.
        // It is deleted only when its md5 is the one that was just installed, so a different file with that name is never removed.
        public static void Done(string name, string md5)
        {
            try
            {
                if (!Usable() || cachedFolder == null) return;
                string path = cachedFolder + name;
                if (!File.Exists(path)) return;
                if (string.Equals(MD5Helper.ComputeFileHash(path), md5, StringComparison.OrdinalIgnoreCase)) File.Delete(path);
            }
            catch (Exception) { }
        }

        // The error text with the import folder and the number of unusable files added, so the player knows where the files belong.
        public static string Hint(string text)
        {
            try
            {
                string folder = Folder();
                if (folder == null) return text;
                string s = text + "\n\nInstaller folder: " + folder;
                if (Mismatched > 0) s += "\n" + Mismatched.ToString() + " file(s) in it are not the version this server needs and were left alone.";
                return s;
            }
            catch (Exception) { return text; }
        }
    }
}
