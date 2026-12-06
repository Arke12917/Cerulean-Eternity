package com.beacon.installer;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.DialogInterface;

import java.io.File;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.List;

/**
 * A plain folder / file chooser dialog over java.io.File (the app has All files access, so the real paths are readable; the Python engine needs real paths).
 * Same idea as the game's own folder picker (docs/client-patches/android_picker/BBPicker.java).
 */
final class FileBrowser {
    /** Receives the chosen path. */
    interface Picked {
        void onPicked(String path);
    }

    /** The most entries listed in one folder; a game folder holds thousands of files and a dialog list that long is unusable. */
    private static final int MAX_ENTRIES = 600;

    /** Never instantiated: the class only holds the chooser function. */
    private FileBrowser() {
    }

    /** Shows the chooser. `wantFile`: pick one file (tap it); otherwise pick a folder (the "Select this folder" button). `start` is the first folder shown. */
    static void pick(final Activity a, final boolean wantFile, String start, final Picked callback) {
        File dir = new File(start == null || start.isEmpty() ? "/storage/emulated/0" : start);
        while (dir != null && !dir.isDirectory()) {
            dir = dir.getParentFile();
        }
        show(a, wantFile, dir == null ? new File("/storage/emulated/0") : dir, callback);
    }

    /** Lists `dir` in a dialog (folders first, each group by name) and shows the next folder when one is tapped, or reports the chosen file or folder. */
    private static void show(final Activity a, final boolean wantFile, final File dir, final Picked callback) {
        File[] kids = dir.listFiles();
        final List<File> shown = new ArrayList<File>();
        if (kids != null) {
            Arrays.sort(kids, new Comparator<File>() {
                public int compare(File x, File y) {
                    if (x.isDirectory() != y.isDirectory()) {
                        return x.isDirectory() ? -1 : 1;
                    }
                    return x.getName().compareToIgnoreCase(y.getName());
                }
            });
            for (File k : kids) {
                if (k.isDirectory() || wantFile) {
                    shown.add(k);
                    if (shown.size() >= MAX_ENTRIES) {
                        break;
                    }
                }
            }
        }
        final List<String> names = new ArrayList<String>();
        names.add(".. (up)");
        for (File k : shown) {
            names.add(k.isDirectory() ? k.getName() + "/" : k.getName());
        }
        AlertDialog.Builder b = new AlertDialog.Builder(a).setTitle(dir.getAbsolutePath());
        b.setItems(names.toArray(new String[0]), new DialogInterface.OnClickListener() {
            public void onClick(DialogInterface d, int which) {
                if (which == 0) {
                    File up = dir.getParentFile();
                    show(a, wantFile, up == null ? dir : up, callback);
                    return;
                }
                File chosen = shown.get(which - 1);
                if (chosen.isDirectory()) {
                    show(a, wantFile, chosen, callback);
                } else {
                    callback.onPicked(chosen.getAbsolutePath());
                }
            }
        });
        if (!wantFile) {
            b.setPositiveButton("Select this folder", new DialogInterface.OnClickListener() {
                public void onClick(DialogInterface d, int w) {
                    callback.onPicked(dir.getAbsolutePath());
                }
            });
        }
        b.setNegativeButton("Cancel", null);
        b.show();
    }
}
