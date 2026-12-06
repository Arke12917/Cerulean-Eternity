package com.beacon.installer;

import android.app.Activity;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.pm.PackageInstaller;
import android.os.Build;

import java.io.File;
import java.io.FileInputStream;
import java.io.InputStream;
import java.io.OutputStream;

/**
 * Installs the APKs the installer built (a Global install is a base APK plus two split APKs, which only a PackageInstaller session can install together).
 * The system shows its own confirmation; the first install of a rebuilt game needs the ORIGINAL game uninstalled (the rebuilt APKs carry the installer's own signing key).
 */
final class ApkInstaller {
    /** Receives text lines for the log. */
    interface Log {
        void line(String text);
    }

    /** The broadcast action the system sends the install result to; scoped to this app by setPackage below. */
    private static final String ACTION = "com.beacon.installer.INSTALL_RESULT";

    /** Never instantiated: the class only holds the install function. */
    private ApkInstaller() {
    }

    /** Starts one install session for every .apk file in `dir`; the result arrives through `log`. */
    static void install(final Activity a, File dir, final Log log) throws Exception {
        File[] apks = dir.listFiles();
        if (apks == null) {
            throw new IllegalStateException("no apk folder: " + dir);
        }
        PackageInstaller installer = a.getPackageManager().getPackageInstaller();
        int id = installer.createSession(new PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL));
        PackageInstaller.Session session = installer.openSession(id);
        int count = 0;
        for (File apk : apks) {
            if (!apk.getName().endsWith(".apk")) {
                continue;
            }
            InputStream in = new FileInputStream(apk);
            OutputStream out = session.openWrite(apk.getName(), 0, apk.length());
            // One mebibyte at a time keeps memory small while copying APKs of up to 2 GB into the session.
            byte[] buffer = new byte[1 << 20];
            int n;
            while ((n = in.read(buffer)) > 0) {
                out.write(buffer, 0, n);
            }
            session.fsync(out);
            out.close();
            in.close();
            count++;
        }
        if (count == 0) {
            session.abandon();
            throw new IllegalStateException("no .apk files in " + dir);
        }
        // Receives the session result: the system asks for confirmation first (PENDING_USER_ACTION), then reports success or an error.
        BroadcastReceiver receiver = new BroadcastReceiver() {
            public void onReceive(Context c, Intent i) {
                int status = i.getIntExtra(PackageInstaller.EXTRA_STATUS, -1);
                if (status == PackageInstaller.STATUS_PENDING_USER_ACTION) {
                    Intent confirm = i.getParcelableExtra(Intent.EXTRA_INTENT);
                    confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
                    c.startActivity(confirm);
                    return;
                }
                log.line(status == PackageInstaller.STATUS_SUCCESS ? "Installed." : "Install result " + status + ": " + i.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE));
                c.unregisterReceiver(this);
            }
        };
        IntentFilter filter = new IntentFilter(ACTION);
        if (Build.VERSION.SDK_INT >= 33) {
            a.registerReceiver(receiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            a.registerReceiver(receiver, filter);
        }
        Intent result = new Intent(ACTION).setPackage(a.getPackageName());
        PendingIntent pending = PendingIntent.getBroadcast(a, id, result, PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_MUTABLE);
        session.commit(pending.getIntentSender());
        log.line("Installing " + count + " APK(s)... confirm in the system dialog.");
    }
}
