package com.beacon.picker;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;
import android.content.Intent;
import android.net.Uri;
import android.os.Build;
import android.os.Environment;
import android.os.Process;
import android.util.Log;
import android.provider.Settings;

import java.io.File;
import java.io.FileOutputStream;

/**
 * Android counterpart of the iOS libbbpick.dylib (docs/client-patches/ios_hybrid/picker/bbpick.c): the player picks the folder that holds the installer's output once, and the patched
 * GameUpdate.dll reads it (GameConfigs.GetImportFolder, importhook mode "@dyn=<fallback>"). The two sides only exchange small files in the app's external files dir (= Unity's persistentDataPath):
 *   BlackBeaconNeedFolder.txt  written by the DLL when the updater needs a folder; this class polls for it. Its text is "1" when the server-address bundle could not be found anywhere
 *                              (the folder must hold that bundle) and "2" when the saved folder is missing or unusable (any usable folder will do, an empty one too)
 *   BlackBeaconImport.path     written here: the folder the player picked, always ending in "/"
 * Flow (same texts as iOS): marker -> "Select the folder that contains the installer files." [Select folder] -> folder chooser -> folder checked (All files access granted? readable? holds the
 * address bundle unless the marker said "2"? not the game's own storage?) -> "Folder saved. Close the game and open it again." [Exit Game] (the address bundle is read at boot, so a relaunch is unavoidable).
 * Reading the picked folder with plain file paths needs the "All files access" permission (the manifest declares it); a missing grant opens that Settings page and
 * the flow continues by itself when the player comes back.
 * Entry point: BBPicker.start(activity), called once from the main activity's onCreate (smali hook).
 */
public final class BBPicker {
    private static final String MARKER = "BlackBeaconNeedFolder.txt";
    private static final String PATH_FILE = "BlackBeaconImport.path";
    private static final String ADDRESS_BUNDLE = "6712a05740da999dbb9427c4fbb05d64.ab";     // md5 of assets/product/common/gameconfigs.prefab, the server-address bundle
    private static final long POLL_MS = 600;
    private static final String TAG = "BBPicker";
    private static final String NO_ACCESS = "unable to access files, please grant permission in settings app";

    private static boolean started;
    private static boolean busy;                  // a dialog / picker is up
    private static String pending;                // picked folder waiting for the All files access grant
    private static boolean waitingGrant;          // the Settings page for All files access is open
    private static boolean needBundle = true;     // the marker said "1": the folder must hold the address bundle; "2": any usable folder will do

    private BBPicker() {
    }

    /** Starts the marker watcher (once per process). A marker left over from an earlier run is removed first: the DLL writes a fresh one if the address bundle is still missing. */
    public static synchronized void start(final Activity a) {
        if (started) {
            return;
        }
        started = true;
        File dir = a.getExternalFilesDir(null);
        if (dir == null) {
            return;
        }
        new File(dir, MARKER).delete();
        Thread t = new Thread(new Runnable() {
            public void run() {
                watch(a);
            }
        }, "bbpicker");
        t.setDaemon(true);
        t.start();
    }

    private static void watch(final Activity a) {
        File dir = a.getExternalFilesDir(null);
        while (true) {
            try {
                Thread.sleep(POLL_MS);
            } catch (InterruptedException e) {
                return;
            }
            try {
                if (waitingGrant && hasAllFiles()) {
                    Log.i(TAG, "All files access granted");
                    waitingGrant = false;
                    final String p = pending;
                    pending = null;
                    if (p != null) {
                        onPicked(a, p);
                    } else {
                        a.runOnUiThread(new Runnable() {
                            public void run() {
                                askSelect(a);
                            }
                        });
                    }
                } else if (waitingGrant) {
                    // still waiting for the Settings page
                } else if (!busy && pending == null && new File(dir, MARKER).exists()) {
                    busy = true;
                    needBundle = !"2".equals(readText(new File(dir, MARKER)));
                    a.runOnUiThread(new Runnable() {
                        public void run() {
                            askSelect(a);
                        }
                    });
                }
            } catch (Throwable e) {
                // never let the watcher die or crash the game
            }
        }
    }

    /** The text of a small file, trimmed; "" when it cannot be read. */
    private static String readText(File f) {
        try {
            java.io.FileInputStream in = new java.io.FileInputStream(f);
            byte[] b = new byte[16];
            int n = in.read(b);
            in.close();
            return n > 0 ? new String(b, 0, n, "UTF-8").trim() : "";
        } catch (Throwable e) {
            return "";
        }
    }

    /**
     * True when the folder is the game's own update folder (<files dir>/update, as in the DLL), one inside it, or one that contains it (the app's files dir, its Android/data folder,
     * the storage root): the updater deletes the files it imports from the picked folder, so such a folder must never be accepted (docs/client-patches/dll/index.md D15).
     */
    private static boolean isGameStorage(Activity a, File dir) {
        try {
            File files = a.getExternalFilesDir(null);
            String upd = new File(files, "update").getCanonicalPath() + "/";
            String sel = dir.getCanonicalPath() + "/";
            return sel.equals(upd) || upd.startsWith(sel) || sel.startsWith(upd) || sel.equals("/storage/emulated/0/") || sel.equals("/storage/emulated/") || sel.equals("/storage/");
        } catch (Throwable e) {
            return true;
        }
    }

    private static boolean hasAllFiles() {
        return Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager();
    }

    /** One alert with one button (same as iOS: the only way on is the picker). */
    private static void alert(final Activity a, final String msg, final String button, final Runnable then) {
        a.runOnUiThread(new Runnable() {
            public void run() {
                new AlertDialog.Builder(a).setMessage(msg).setCancelable(false).setPositiveButton(button, new DialogInterface.OnClickListener() {
                    public void onClick(DialogInterface d, int w) {
                        d.dismiss();
                        then.run();
                    }
                }).show();
            }
        });
    }

    private static void askSelect(final Activity a) {
        if (!hasAllFiles()) {                                        // the picked folder is read with plain file paths: ask for the grant FIRST
            Log.i(TAG, "no All files access: opening Settings first");
            waitingGrant = true;
            alert(a, NO_ACCESS, "Settings", new Runnable() {
                public void run() {
                    openAllFilesSettings(a);
                }
            });
            return;
        }
        alert(a, "Select the folder that contains the installer files.\n(You can pick any folder, e.g. one inside Downloads. Files the game needs are moved from it into the game and removed from the folder.)", "Select folder", new Runnable() {
            public void run() {
                browse(a, new File("/storage/emulated/0/Download"));
            }
        });
    }

    /**
     * The folder chooser: an in-app list of real folders (needs All files access, which the game needs anyway to read the result). The system picker (ACTION_OPEN_DOCUMENT_TREE) is NOT used:
     * Android 16 refused every folder here ("Can't use this folder"), even a new one made inside Downloads. Starts in Downloads; a folder that already holds the address bundle is marked with *.
     */
    private static void browse(final Activity a, final File dir) {
        final File[] kids = dir.listFiles();
        final java.util.ArrayList<File> subs = new java.util.ArrayList<File>();
        if (kids != null) {
            for (File k : kids) {
                if (k.isDirectory() && !k.getName().startsWith(".")) {
                    subs.add(k);
                }
            }
        }
        java.util.Collections.sort(subs, new java.util.Comparator<File>() {
            public int compare(File x, File y) {
                return x.getName().compareToIgnoreCase(y.getName());
            }
        });
        final boolean canUp = dir.getParentFile() != null && !dir.getAbsolutePath().equals("/storage");
        final java.util.ArrayList<String> names = new java.util.ArrayList<String>();
        if (canUp) {
            names.add("..  (up)");
        }
        for (File s : subs) {
            names.add(s.getName() + (new File(s, ADDRESS_BUNDLE).isFile() ? "   *" : "") + "/");
        }
        final boolean holds = new File(dir, ADDRESS_BUNDLE).isFile();
        a.runOnUiThread(new Runnable() {
            public void run() {
                new AlertDialog.Builder(a).setTitle(dir.getAbsolutePath() + "/" + (holds ? "   * (installer files here)" : "")).setCancelable(false)
                        .setItems(names.toArray(new String[0]), new DialogInterface.OnClickListener() {
                            public void onClick(DialogInterface d, int which) {
                                int i = canUp ? which - 1 : which;
                                browse(a, i < 0 ? dir.getParentFile() : subs.get(i));
                            }
                        }).setPositiveButton("Use this folder", new DialogInterface.OnClickListener() {
                            public void onClick(DialogInterface d, int w) {
                                final String path = dir.getAbsolutePath() + "/";
                                Log.i(TAG, "chosen " + path);
                                new Thread(new Runnable() {
                                    public void run() {
                                        onPicked(a, path);
                                    }
                                }).start();
                            }
                        }).show();
            }
        });
    }

    private static void onPicked(final Activity a, final String path) {
        Log.i(TAG, "check " + path + " allFiles=" + hasAllFiles());
        if (path == null) {
            alert(a, NO_ACCESS, "Select folder", new Runnable() {
                public void run() {
                    askSelect(a);
                }
            });
            return;
        }
        if (!hasAllFiles()) {
            pending = path;                                          // the watcher continues when the grant arrives
            waitingGrant = true;
            alert(a, NO_ACCESS, "Settings", new Runnable() {
                public void run() {
                    openAllFilesSettings(a);
                }
            });
            return;
        }
        File dir = new File(path);
        String[] list = dir.isDirectory() ? dir.list() : null;
        Log.i(TAG, "readable=" + (list != null) + " addressBundle=" + new File(dir, ADDRESS_BUNDLE).isFile());
        if (list == null) {
            alert(a, NO_ACCESS, "Select folder", new Runnable() {
                public void run() {
                    askSelect(a);
                }
            });
            return;
        }
        if (isGameStorage(a, dir)) {
            alert(a, "This folder cannot be used: it is the game's own storage, and files imported from the folder you select are deleted from it. Make a new, separate folder (for example inside Downloads) and select that.", "Select folder", new Runnable() {
                public void run() {
                    askSelect(a);
                }
            });
            return;
        }
        if (needBundle && !new File(dir, ADDRESS_BUNDLE).isFile()) {
            alert(a, "unable to load patched address bundle", "Select folder", new Runnable() {
                public void run() {
                    askSelect(a);
                }
            });
            return;
        }
        try {
            File files = a.getExternalFilesDir(null);
            FileOutputStream o = new FileOutputStream(new File(files, PATH_FILE));
            o.write(path.getBytes("UTF-8"));
            o.close();
            new File(files, MARKER).delete();
        } catch (Throwable e) {
            alert(a, NO_ACCESS, "Select folder", new Runnable() {
                public void run() {
                    askSelect(a);
                }
            });
            return;
        }
        if (!needBundle) {                                           // marker "2": the startup gate re-checks the folder every frame, no restart is needed
            alert(a, "Folder saved.", "OK", new Runnable() {
                public void run() {
                }
            });
            return;
        }
        alert(a, "Folder saved. Close the game and open it again.", "Exit Game", new Runnable() {
            public void run() {
                a.finishAffinity();
                Process.killProcess(Process.myPid());
            }
        });
    }

    private static void openAllFilesSettings(Activity a) {
        Intent i;
        try {
            i = new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + a.getPackageName()));
            a.startActivity(i);
        } catch (Throwable e) {
            a.startActivity(new Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION));
        }
    }
}
