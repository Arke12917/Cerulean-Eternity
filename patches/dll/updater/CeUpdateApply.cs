using System;
using System.Collections;
using System.IO;
using System.Security.Cryptography;
using System.Text;

// Applying one update step to the game's update folder: the C# twin of installer/updapply.py (apply_step, plan, build_new, patch_record, recover).
// The step file layout is the one at the top of installer/updstep.py.
namespace Game
{
    public static partial class CeUpdate
    {
        // The entries of the steps downloaded for this update, by step number: an object[] holding names, base md5s, new md5s, ops, flags, sizes and blobs (the layout of installer/updstep.py), or null.
        private static object[] parsedSteps;

        // Big-endian numbers and strings of a step file, read at `pos` (moved on).
        private static int ReadU16(byte[] b, ref int pos)
        {
            int v = (b[pos] << 8) | b[pos + 1];
            pos += 2;
            return v;
        }

        private static long ReadU32(byte[] b, ref int pos)
        {
            long v = ((long)b[pos] << 24) | ((long)b[pos + 1] << 16) | ((long)b[pos + 2] << 8) | b[pos + 3];
            pos += 4;
            return v;
        }

        private static long ReadU64(byte[] b, ref int pos)
        {
            long hi = ReadU32(b, ref pos);
            long lo = ReadU32(b, ref pos);
            return (hi << 32) | lo;
        }

        private static string ReadString(byte[] b, ref int pos)
        {
            int n = ReadU16(b, ref pos);
            string s = Encoding.UTF8.GetString(b, pos, n);
            pos += n;
            return s;
        }

        // Reads a step file into an object[] of entry arrays (names, bases, news, ops, flags, sizes, blobs); raises for anything that is not a step of this version.
        private static object[] ParseStep(byte[] b)
        {
            if (b.Length < 5 || b[0] != (byte)'C' || b[1] != (byte)'E' || b[2] != (byte)'U' || b[3] != (byte)'S') throw new IOException("not an update step");
            if (b[4] != 1) throw new IOException("update step of another version");
            int pos = 5;
            ReadString(b, ref pos);
            ReadString(b, ref pos);
            int count = (int)ReadU32(b, ref pos);
            string[] names = new string[count], bases = new string[count], news = new string[count];
            int[] ops = new int[count], flags = new int[count];
            long[] sizes = new long[count];
            byte[][] blobs = new byte[count][];
            for (int i = 0; i < count; i++)
            {
                names[i] = ReadString(b, ref pos);
                ops[i] = b[pos++]; flags[i] = b[pos++];
                bases[i] = ReadString(b, ref pos); news[i] = ReadString(b, ref pos);
                sizes[i] = ReadU64(b, ref pos);
                int len = (int)ReadU32(b, ref pos);
                blobs[i] = new byte[len];
                Buffer.BlockCopy(b, pos, blobs[i], 0, len);
                pos += len;
            }
            if (pos != b.Length) throw new IOException("update step has bytes after its last entry");
            object[] r = new object[7];
            r[0] = names; r[1] = bases; r[2] = news; r[3] = ops; r[4] = flags; r[5] = sizes; r[6] = blobs;
            return r;
        }

        // Background: downloads the steps the files need, builds the new files, writes them and the records. Sets state 6 when done, 7 on a failure (with the text in `failure`).
        private static void ApplyWork()
        {
            try
            {
                parsedSteps = new object[stepTo.Length + 1];
                DownloadNeededSteps();
                byte[][] built = BuildAll();
                ArrayList names = new ArrayList(), here = new ArrayList(), finals = new ArrayList();
                for (int t = 0; t < taskName.Count; t++)
                {
                    if ((bool)taskInImport[t]) continue;
                    int[] chain = (int[])taskChain[t];
                    names.Add(taskName[t]); here.Add(built[t]); finals.Add(chain[chain.Length - 1]);
                }
                finals.AddRange(rowChange);
                Commit(names, here, finals);
                for (int t = 0; t < taskName.Count; t++)
                    if ((bool)taskInImport[t] && built[t] != null) WriteBeside(importDir + (string)taskName[t], built[t]);
                CleanImport(finals);
                Log("updated " + taskName.Count.ToString() + " files, " + rowChange.Count.ToString() + " record rows, to " + latestStamp);
                state = 6;
            }
            catch (Exception e)
            {
                failure = e.Message;
                Log("update failed: " + e.ToString());
                state = 7;
            }
        }

        // Downloads each step some task needs once, checks it against the signed index and parses it into parsedSteps.
        private static void DownloadNeededSteps()
        {
            for (int t = 0; t < taskChain.Count; t++)
            {
                int[] chain = (int[])taskChain[t];
                for (int k = 0; k < chain.Length; k++)
                {
                    int no = cStep[chain[k]];
                    if (parsedSteps[no] != null) continue;
                    byte[] data = DownloadAny(stepUrls[no - 1], true);
                    string sha;
                    using (SHA256 h = SHA256.Create()) sha = ToHex(h.ComputeHash(data));
                    if (data.Length != stepSize[no - 1] || sha != stepSha[no - 1]) throw new IOException("the download of " + stepTo[no - 1] + " does not match the signed index");
                    parsedSteps[no] = ParseStep(data);
                }
            }
        }

        // The final bytes of every task (null for a removed file), built through all its changes in memory (installer/updapply.py build_all).
        private static byte[][] BuildAll()
        {
            byte[][] built = new byte[taskName.Count][];
            for (int t = 0; t < taskName.Count; t++)
            {
                string source = (string)taskSource[t];
                byte[] data = source.Length > 0 ? File.ReadAllBytes(source) : null;
                int[] chain = (int[])taskChain[t];
                for (int k = 0; k < chain.Length; k++) data = BuildNew((object[])parsedSteps[cStep[chain[k]]], (string)taskName[t], data);
                built[t] = data;
            }
            return built;
        }

        // The folder of the game's update files.
        private static string Dir()
        {
            return GameToLua.LoadDll.s_UpdateDir;
        }

        // The bytes the entry of `name` in `step` turns `data` (null for no file) into, checked against the entry's md5 and size and against the md5 of `data` it was made for (installer/updapply.py build_new).
        private static byte[] BuildNew(object[] step, string name, byte[] data)
        {
            string[] names = (string[])step[0];
            int i = -1;
            for (int k = 0; k < names.Length && i < 0; k++) if (names[k] == name) i = k;
            if (i < 0) throw new IOException("the update has no entry for " + name);
            string have = data == null ? "" : Md5Of(data);
            if (have != ((string[])step[1])[i]) throw new IOException("the file " + name + " is not the one the update was made for");
            int op = ((int[])step[3])[i];
            if (op == OpRemove) return null;
            byte[] blob = ((byte[][])step[6])[i];
            byte[] outData = op == OpFull ? Inflate(blob, 0, blob.Length) : DeltaApply(data == null ? new byte[0] : data, blob);
            if (Md5Of(outData) != ((string[])step[2])[i] || outData.Length != ((long[])step[5])[i]) throw new IOException("the rebuilt file " + name + " is not the one the update promises");
            return outData;
        }

        // Writes the built files and the records with the old copies kept in the work folder and a journal (installer/updapply.py update); an error puts everything back.
        private static void Commit(ArrayList names, ArrayList built, ArrayList finals)
        {
            string work = Dir() + WorkDir;
            Recover(work);
            try
            {
                Directory.CreateDirectory(work + "/" + BackupDir);
                using (StreamWriter journal = new StreamWriter(work + "/" + JournalFile))
                {
                    for (int t = 0; t < names.Count; t++)
                    {
                        string name = (string)names[t];
                        string path = Dir() + name;
                        if (File.Exists(path)) File.Copy(path, work + "/" + BackupDir + "/" + name, true);
                        journal.WriteLine(name);
                        journal.Flush();
                        if (built[t] == null) { if (File.Exists(path)) File.Delete(path); }
                        else File.WriteAllBytes(path, (byte[])built[t]);
                    }
                    UpdateRecord(finals, work, journal, RecordLocal);
                    UpdateRecord(finals, work, journal, RecordRemote);
                }
            }
            catch (Exception)
            {
                Recover(work);
                throw;
            }
            Directory.Delete(work, true);
        }

        // Replaces the file at `path` with `data` by writing a neighbour first, so a crash never leaves half a file under the real name; writes in place when the rename is refused (installer/updapply.py write_beside).
        private static void WriteBeside(string path, byte[] data)
        {
            string temp = path + ".ceu-tmp";
            File.WriteAllBytes(temp, data);
            try
            {
                if (File.Exists(path)) File.Delete(path);
                File.Move(temp, path);
            }
            catch (Exception)
            {
                File.WriteAllBytes(path, data);
                if (File.Exists(temp)) File.Delete(temp);
            }
        }

        // Changes the rows of the final changes in one record file (backed up and journaled first); a record that does not exist is skipped.
        private static void UpdateRecord(ArrayList finals, string work, StreamWriter journal, string record)
        {
            string path = Dir() + record;
            if (!File.Exists(path)) return;
            File.Copy(path, work + "/" + BackupDir + "/" + record, true);
            journal.WriteLine(record);
            journal.Flush();
            string text = File.ReadAllText(path);
            for (int k = 0; k < finals.Count; k++)
            {
                int c = (int)finals[k];
                text = PatchRecord(text, cName[c], cNew[c], cSize[c]);
            }
            File.WriteAllBytes(path, new UTF8Encoding(false).GetBytes(text));
        }

        // Deletes the copies in the import folder of the given files whose md5 is not the final one, as the game itself deletes a file it has taken over; a file that cannot be deleted is left.
        private static void CleanImport(ArrayList finals)
        {
            if (importDir.Length == 0) return;
            for (int k = 0; k < finals.Count; k++)
            {
                int c = (int)finals[k];
                string path = importDir + cName[c];
                try { if (File.Exists(path) && FileMd5(path) != cNew[c]) File.Delete(path); }
                catch (Exception e) { Log("could not delete " + path + ": " + e.Message); }
            }
        }

        // The record text with the row of `name` set to md5 and size, added when missing, or removed when md5 is empty (installer/updapply.py patch_record).
        private static string PatchRecord(string text, string name, string md5, long size)
        {
            string key = "\"" + name + "\":{\"Md5\":\"";
            int at = text.IndexOf(key, StringComparison.Ordinal);
            if (at >= 0)
            {
                int rowEnd = text.IndexOf('}', at) + 1;
                if (md5.Length == 0)
                {
                    if (rowEnd < text.Length && text[rowEnd] == ',') rowEnd++;
                    return text.Substring(0, at) + text.Substring(rowEnd);
                }
                int sizeKey = text.IndexOf("\",\"Size\":", at, StringComparison.Ordinal);
                int sizeEnd = sizeKey + 9;
                while (sizeEnd < text.Length && text[sizeEnd] >= '0' && text[sizeEnd] <= '9') sizeEnd++;
                return text.Substring(0, at + key.Length) + md5.ToUpperInvariant() + "\",\"Size\":" + size.ToString() + text.Substring(sizeEnd);
            }
            if (md5.Length == 0) return text;
            string open = "\"Versions\":{";
            int ins = text.IndexOf(open, StringComparison.Ordinal) + open.Length;
            return text.Substring(0, ins) + "\"" + name + "\":{\"Md5\":\"" + md5.ToUpperInvariant() + "\",\"Size\":" + size.ToString() + ",\"ResCategory\":0,\"Language\":null}," + text.Substring(ins);
        }

        // Puts back every file the journal in `work` names from the backup folder (or deletes it when it was new), then removes `work`. Used after an error and at the next start after a crash.
        private static void Recover(string work)
        {
            if (!Directory.Exists(work)) return;
            string journal = work + "/" + JournalFile;
            if (File.Exists(journal))
            {
                string[] names = File.ReadAllText(journal).Split('\n');
                for (int i = 0; i < names.Length; i++)
                {
                    if (names[i].Length == 0) continue;
                    string saved = work + "/" + BackupDir + "/" + names[i];
                    string target = Dir() + names[i];
                    if (File.Exists(saved)) File.Copy(saved, target, true);
                    else if (File.Exists(target)) File.Delete(target);
                }
            }
            Directory.Delete(work, true);
        }
    }
}
