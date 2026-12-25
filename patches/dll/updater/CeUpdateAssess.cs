using System;
using System.Collections;
using System.IO;
using System.Text;

// Looking at the real files: the C# twin of installer/updapply.py assess, remaining, records_agree and the import-folder rules.
namespace Game
{
    public static partial class CeUpdate
    {
        // The files to rebuild: name, the path to start from ("" for a file that does not exist yet) and the change numbers still to apply (an int[]).
        // Whether each task's source and destination is the import folder (a boxed bool), see installer/updapply.py Task.in_import.
        private static ArrayList taskName, taskSource, taskChain, taskInImport;
        // The final change number of each file that is right but whose record row is not.
        private static ArrayList rowChange;
        // The folder the game copies files from, or "" when there is none or it cannot be used.
        private static string importDir;

        // The folder the game copies its files from, "" when it is missing, or the same place as the update folder or inside or around it (deleting there would hurt the game's own files).
        private static string ImportDir()
        {
            try
            {
                string folder = Game.GameConfigs.GetImportFolder();
                if (folder == null || folder.Length == 0 || !Directory.Exists(folder)) return "";
                if (!folder.EndsWith("/")) folder += "/";
                string update = GameToLua.LoadDll.s_UpdateDir;
                if (folder.StartsWith(update, StringComparison.OrdinalIgnoreCase) || update.StartsWith(folder, StringComparison.OrdinalIgnoreCase)) return "";
                return folder;
            }
            catch (Exception) { return ""; }
        }

        // The numbers of the changes of file `name`, in step order (the index lists them in that order).
        private static int[] ChainOf(string name)
        {
            ArrayList list = new ArrayList();
            for (int i = 0; i < cName.Length; i++) if (cName[i] == name) list.Add(i);
            int[] r = new int[list.Count];
            for (int i = 0; i < r.Length; i++) r[i] = (int)list[i];
            return r;
        }

        // The changes of `chain` after position `from`.
        private static int[] After(int[] chain, int from)
        {
            int[] r = new int[chain.Length - from];
            Array.Copy(chain, from, r, 0, r.Length);
            return r;
        }

        // The changes of `chain` still to apply to a file whose md5 is `md5` (installer/updapply.py remaining): the ones after the release it is at, all of them when it is the first release, null when it is none of them.
        private static int[] Remaining(int[] chain, string md5)
        {
            if (md5.Length > 0)
                for (int j = chain.Length - 1; j >= 0; j--)
                    if (cNew[chain[j]] == md5) return After(chain, j + 1);
            if (cBase[chain[0]] == md5) return chain;
            return null;
        }

        // The lower-case md5 of `name` in the record text, or "" when the record has no such row.
        private static string RecordMd5(string text, string name)
        {
            string key = "\"" + name + "\":{\"Md5\":\"";
            int at = text.IndexOf(key, StringComparison.Ordinal);
            if (at < 0) return "";
            return text.Substring(at + key.Length, 32).ToLowerInvariant();
        }

        // True when every record that exists has the row of `name` at `md5` ("" means no row).
        private static bool RecordsAgree(string name, string md5)
        {
            string[] records = new string[2];
            records[0] = RecordLocal; records[1] = RecordRemote;
            for (int i = 0; i < records.Length; i++)
            {
                string path = Dir() + records[i];
                if (File.Exists(path) && RecordMd5(File.ReadAllText(path), name) != md5) return false;
            }
            return true;
        }

        // Looks at every file the index tracks (installer/updapply.py assess). Fills the task and row lists and totalSize (the steps they need); logs the files that are absent, wrong or left alone.
        // True when anything has to be done.
        private static bool Assess()
        {
            taskName = new ArrayList(); taskSource = new ArrayList(); taskChain = new ArrayList(); taskInImport = new ArrayList(); rowChange = new ArrayList();
            importDir = ImportDir();
            ArrayList seen = new ArrayList();
            for (int i = 0; i < cName.Length; i++)
            {
                if (seen.Contains(cName[i])) continue;
                seen.Add(cName[i]);
                AssessFile(cName[i]);
            }
            bool[] need = new bool[stepTo.Length + 1];
            for (int t = 0; t < taskChain.Count; t++)
            {
                int[] chain = (int[])taskChain[t];
                for (int k = 0; k < chain.Length; k++) need[cStep[chain[k]]] = true;
            }
            totalSize = 0;
            for (int s = 1; s < need.Length; s++) if (need[s]) totalSize += stepSize[s - 1];
            return taskName.Count > 0 || rowChange.Count > 0;
        }

        // Sorts one file into the lists of Assess.
        private static void AssessFile(string name)
        {
            int[] chain = ChainOf(name);
            string final = cNew[chain[chain.Length - 1]];
            string path = Dir() + name;
            string have = FileMd5(path);
            if (have == final)
            {
                if (!RecordsAgree(name, final)) rowChange.Add(chain[chain.Length - 1]);
                return;
            }
            int[] todo = Remaining(chain, have);
            string source = path;
            string other = importDir.Length > 0 ? importDir + name : "";
            if (other.Length > 0 && File.Exists(other) && (todo == null || have.Length == 0))
            {
                int[] copy = Remaining(chain, FileMd5(other));
                if (copy != null) { todo = copy; source = other; }
            }
            if (todo == null)
            {
                if ((cFlags[chain[0]] & FlagAddress) != 0) Log("left alone (own server): " + name);
                else if (have.Length == 0) Log("absent, the game has to bring it first: " + name);
                else throw new IOException("the file " + name + " is not any release this update knows; run the installer to repair the game");
                return;
            }
            if (todo.Length == 0) return;
            taskName.Add(name); taskSource.Add(File.Exists(source) ? source : ""); taskChain.Add(todo); taskInImport.Add(source == other);
        }
    }
}
