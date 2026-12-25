using System;
using System.Collections;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

// The in-game updater: checks the signed release index on GitHub, asks the player, then downloads and applies the update steps.
// It is the C# twin of installer/updapply.py; the rules are the ones at the top of that file.
// Plain base-library code only (no generics, lambdas, LINQ, nested types, string switch or array literals): the tool that copies this class into the game's
// DLL carries nothing else over. The stubs at the bottom of the file stand for the updater's own members and are mapped onto the real ones by that tool.
namespace UnityEngine.Events
{
    // Stub of the engine's UnityAction delegate; references to it go to the DLL's own reference to the real type.
    public delegate void UnityAction();
}

namespace GameToLua
{
    // Stub of GameToLua.CheckUpdate: the private members of the game's updater this class calls.
    public static class CheckUpdate
    {
        public static void ShowNotifyMsg(UnityEngine.Events.UnityAction confirmCb, string message, string title, string confirmTxt, string cancelTxt, UnityEngine.Events.UnityAction cancelCb, bool notClose, int btnCount, bool closeWinOnConfirmClick) { }
        public static void SetLoadingStageText(string text) { }
        public static void QuitApplication() { }
    }

    // Stub of GameToLua.LoadDll: the folder of the game's own update files, with a trailing slash.
    public static class LoadDll
    {
        public static string s_UpdateDir;
    }
}

namespace Game
{
    // Stub of Game.GameConfigs: the folder the game copies its files from (the installer's output folder), with a trailing slash.
    public static class GameConfigs
    {
        public static string TestFolder;
        public static string GetImportFolder() { return TestFolder; }
    }

    public static partial class CeUpdate
    {
        // The target this build of the updater serves (global, cn or ios): it picks the index. The build defines one of the symbols below.
#if TARGET_CN
        private const string Target = "cn";
#elif TARGET_IOS
        private const string Target = "ios";
#else
        private const string Target = "global";
#endif

        // Log file in the update folder: one line per event, for diagnosing a player's problem.
        private const string LogFile = "ce_update_log.txt";

        // The work folder of a step and its parts (installer/updapply.py WORK_DIR and friends).
        private const string WorkDir = ".ceu";
        private const string BackupDir = "backup";
        private const string JournalFile = "journal.txt";

        // The records the game keeps of its files; each is patched to the new md5s so the game accepts the new files.
        private const string RecordLocal = "update_version_md5";
        private const string RecordRemote = "remote_version_md5";

        // Seconds a download may stall before it is given up, in milliseconds because that is what the web classes take.
        private const int TimeoutMs = 20000;

        // The steps of the update (op codes and flag of installer/updstep.py).
        private const int OpRemove = 0;
        private const int OpFull = 1;
        private const int OpDelta = 2;
        private const int FlagAddress = 1;

        // Where the updater is: 0 not started, 1 checking, 2 asking the player, 3 waiting for the player's answer, 4 downloading and applying, 5 nothing to do (let the game go on), 6 finished and the game must be reopened, 7 failed.
        private static int state;
        // The text of the failure, shown to the player and written to the log.
        private static string failure;
        // Bytes done and total of the current download, for the progress text.
        private static long doneBytes;
        private static long totalBytes;
        // The steps of the index as parallel arrays: target stamp, size, SHA-256 and the URLs (each a string[]).
        private static string[] stepTo, stepSha;
        private static long[] stepSize;
        private static string[][] stepUrls;
        // The file changes of the index as parallel arrays (installer/updrelease.py Change): step number, name, flags, md5 before, md5 after, size after.
        private static int[] cStep, cFlags;
        private static string[] cName, cBase, cNew;
        private static long[] cSize;
        // The text the player sees: the latest stamp, the notes of the release and the total size to download.
        private static string latestStamp, notes;
        private static long totalSize;

        // The updater polls this once per frame in place of the head of CheckUpdateMd5: false holds the game's own update check, true lets it go on.
        public static bool Step()
        {
            try
            {
                if (state == 0) { state = 1; Start(new ThreadStart(CheckWork)); return false; }
                if (state == 1) return false;
                if (state == 2) { Ask(); return false; }
                if (state == 3) return false;
                if (state == 4) { GameToLua.CheckUpdate.SetLoadingStageText(ProgressText()); return false; }
                if (state == 6) { Finished(); return false; }
                if (state == 7) { Failed(); return false; }
            }
            catch (Exception e)
            {
                Log("Step failed: " + e.ToString());
                return true;
            }
            return true;
        }

        // Starts `work` on a background thread so the game's loading screen keeps drawing.
        private static void Start(ThreadStart work)
        {
            Thread t = new Thread(work);
            t.IsBackground = true;
            t.Start();
        }

        // Appends one line to the log; a failure to write is ignored because logging must never stop an update.
        private static void Log(string line)
        {
            try { File.AppendAllText(GameToLua.LoadDll.s_UpdateDir + LogFile, DateTime.Now.ToString("s") + " " + line + "\n"); }
            catch (Exception) { }
        }

        // The loading text while an update downloads.
        private static string ProgressText()
        {
            return TxtProgress + (doneBytes / 1024).ToString() + " / " + (totalBytes / 1024).ToString() + " KB";
        }

        // The download of `url`, tried with the given timeout; counts the bytes into doneBytes and totalBytes when `count` is true. Raises on any failure.
        private static byte[] Download(string url, bool count)
        {
            HttpWebRequest req = (HttpWebRequest)WebRequest.Create(url);
            req.Timeout = TimeoutMs;
            req.ReadWriteTimeout = TimeoutMs;
            req.UserAgent = "CeruleanEternityUpdater";
            using (WebResponse resp = req.GetResponse())
            using (Stream s = resp.GetResponseStream())
            using (MemoryStream ms = new MemoryStream())
            {
                if (count) totalBytes = doneBytes + resp.ContentLength;
                byte[] buf = new byte[16384];
                int n = s.Read(buf, 0, buf.Length);
                while (n > 0)
                {
                    ms.Write(buf, 0, n);
                    if (count) doneBytes += n;
                    n = s.Read(buf, 0, buf.Length);
                }
                return ms.ToArray();
            }
        }

        // The first of the URLs that downloads; raises the last error when none does.
        private static byte[] DownloadAny(string[] urls, bool count)
        {
            Exception last = null;
            for (int i = 0; i < urls.Length; i++)
            {
                try { return Download(urls[i], count); }
                catch (Exception e) { last = e; Log("download failed " + urls[i] + ": " + e.Message); }
            }
            throw new IOException("no download worked: " + (last == null ? "no address" : last.Message));
        }

        // Lower-case hex of `data`.
        private static string ToHex(byte[] data)
        {
            StringBuilder sb = new StringBuilder();
            for (int i = 0; i < data.Length; i++) sb.Append(data[i].ToString("x2"));
            return sb.ToString();
        }

        // The bytes of a hex string.
        private static byte[] FromHex(string hex)
        {
            byte[] r = new byte[hex.Length / 2];
            for (int i = 0; i < r.Length; i++) r[i] = Convert.ToByte(hex.Substring(2 * i, 2), 16);
            return r;
        }

        // Lower-case md5 of `data`.
        private static string Md5Of(byte[] data)
        {
            using (MD5 h = MD5.Create()) return ToHex(h.ComputeHash(data));
        }

        // Lower-case md5 of the file at `path`, or "" when there is no such file.
        private static string FileMd5(string path)
        {
            return File.Exists(path) ? Md5Of(File.ReadAllBytes(path)) : "";
        }

        // True when `signature` is valid for `data` under either accepted key.
        private static bool SignedByUs(byte[] data, byte[] signature)
        {
            if (PublicKeyA.Length == 64 && Ed25519Verify(FromHex(PublicKeyA), data, signature)) return true;
            return PublicKeyB.Length == 64 && Ed25519Verify(FromHex(PublicKeyB), data, signature);
        }

        // Background: downloads and checks the index, then looks at the real files. Sets state 2 when files need updating, 5 when none do or the check cannot be made.
        private static void CheckWork()
        {
            try
            {
                byte[] index = Download(IndexBase + "index_" + Target + ".txt", false);
                byte[] sig = Download(IndexBase + "index_" + Target + ".sig", false);
                if (!SignedByUs(index, sig)) { Log("index signature is not valid; ignoring it"); state = 5; return; }
                ParseIndex(Encoding.UTF8.GetString(index));
                if (Assess()) { state = 2; return; }
                Log("files are current at " + latestStamp);
            }
            catch (Exception e) { Log("update check failed: " + e.Message); }
            state = 5;
        }

        // Reads the index text into the step and change arrays (installer/updrelease.py read_index).
        private static void ParseIndex(string text)
        {
            string[] lines = text.Split('\n');
            if (lines.Length == 0 || lines[0] != "CEUI1") throw new IOException("not an update index");
            latestStamp = ""; notes = "";
            ArrayList steps = new ArrayList();
            ArrayList changes = new ArrayList();
            for (int i = 1; i < lines.Length; i++)
            {
                int eq = lines[i].IndexOf('=');
                if (eq < 0) continue;
                string key = lines[i].Substring(0, eq), value = lines[i].Substring(eq + 1);
                if (key == "latest") latestStamp = value;
                else if (key == "notes") notes = value;
                else if (key == "step") steps.Add(value.Split('|'));
                else if (key == "change") changes.Add(value.Split('|'));
            }
            int n = steps.Count;
            stepTo = new string[n]; stepSha = new string[n]; stepSize = new long[n]; stepUrls = new string[n][];
            for (int i = 0; i < n; i++)
            {
                string[] p = (string[])steps[i];
                stepTo[i] = p[1]; stepSize[i] = Convert.ToInt64(p[2]); stepSha[i] = p[3];
                stepUrls[i] = new string[p.Length - 4];
                Array.Copy(p, 4, stepUrls[i], 0, p.Length - 4);
            }
            int m = changes.Count;
            cStep = new int[m]; cFlags = new int[m]; cName = new string[m]; cBase = new string[m]; cNew = new string[m]; cSize = new long[m];
            for (int i = 0; i < m; i++)
            {
                string[] p = (string[])changes[i];
                cStep[i] = Convert.ToInt32(p[0]); cName[i] = p[1]; cFlags[i] = Convert.ToInt32(p[2]);
                cBase[i] = p[3]; cNew[i] = p[4]; cSize[i] = Convert.ToInt64(p[5]);
            }
        }

        // Shows the update dialog: Download or Quit. Every update is mandatory (see installer/updrelease.py), so there is no way to go on without it.
        private static void Ask()
        {
            state = 3;
            string msg = TxtAvailable + latestStamp + TxtSizeOpen + (totalSize / 1024 / 1024 + 1).ToString() + TxtSizeClose + (notes.Length > 0 ? "\n" + notes : "");
            GameToLua.CheckUpdate.ShowNotifyMsg(new UnityEngine.Events.UnityAction(OnDownload), msg, TxtTitle, TxtDownload, TxtQuit, new UnityEngine.Events.UnityAction(OnQuit), true, 2, true);
        }

        // The Download button: applies the pending steps on a background thread.
        private static void OnDownload()
        {
            state = 4;
            doneBytes = 0; totalBytes = 0;
            Start(new ThreadStart(ApplyWork));
        }

        // The Quit button.
        private static void OnQuit()
        {
            GameToLua.CheckUpdate.QuitApplication();
        }

        // The Retry button after a failure: asks again from the start.
        private static void OnRetry()
        {
            state = 0;
        }

        // Shows that the update is installed. The game must be reopened, because it may have loaded files the update replaced.
        private static void Finished()
        {
            state = 3;
            GameToLua.CheckUpdate.ShowNotifyMsg(new UnityEngine.Events.UnityAction(OnQuit), TxtInstalled, TxtTitle, TxtQuit, "", null, true, 1, false);
        }

        // Shows the failure with Retry and Quit.
        private static void Failed()
        {
            state = 3;
            GameToLua.CheckUpdate.ShowNotifyMsg(new UnityEngine.Events.UnityAction(OnRetry), TxtFailed + failure, TxtTitle, TxtRetry, TxtQuit, new UnityEngine.Events.UnityAction(OnQuit), true, 2, true);
        }
    }
}
