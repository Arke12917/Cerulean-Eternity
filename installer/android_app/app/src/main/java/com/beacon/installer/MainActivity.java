package com.beacon.installer;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.os.Environment;
import android.provider.Settings;
import android.view.View;
import android.view.ViewGroup;
import android.view.WindowManager;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.TextView;
import android.widget.Toast;

import com.chaquo.python.PyObject;
import com.chaquo.python.Python;
import com.chaquo.python.android.AndroidPlatform;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.File;
import java.util.HashMap;
import java.util.Map;

/**
 * Two screens, like the desktop window (installer/gui.py): first two buttons (Global / CN), then a form with only that version's inputs.
 * The form's steps are: installer data (found by itself), server, original files, full / update, output folder, Start.
 * The engine runs in Python (android_main.py) on a background thread.
 * Reading and writing the game files uses plain paths, so the app needs "All files access" (asked for when the app opens, and again when the run starts if it is still missing).
 */
public class MainActivity extends Activity {
    /** The most log characters kept on screen; a full install writes thousands of lines. */
    private static final int MAX_LOG_CHARS = 20000;

    /**
     * Where the APK signing key lives unless the player picks another: shared storage, NOT the app's private folder, so uninstalling this app does not delete it.
     * Android installs an update of the rebuilt game only when it is signed with the SAME key as the installed one, so a lost key means uninstalling the game (and its data) to update.
     */
    private static final String DEFAULT_KEY = "/storage/emulated/0/CeruleanEternity/signing_key.pem";

    /** The remembered form values (paths and choices), kept between runs of the app. */
    private SharedPreferences prefs;
    /** The text fields of the form: installer data file, server address, output folder and signing key. */
    private EditText payloadPath, server, outPath, keyPath;
    /** The one-line summary of the loaded payload, and the progress log. */
    private TextView summary, log;
    /** The box that holds one path row per original input of the chosen version. */
    private LinearLayout slotsBox;
    /** Selected for a full install; the update choice is the other radio button. */
    private RadioButton modeFull;
    /** Ticked when the player runs their own server and wants its manifest files written. */
    private CheckBox ownManifest;
    /** Start runs the installer; Install APKs hands the built APKs to the system installer. */
    private Button start, installApks;
    /** Spins while a run is going. */
    private ProgressBar busy;
    /** Scrolls the log to its end as lines arrive. */
    private ScrollView logScroll;
    /** The path field of each input row, by the row's key. */
    private final Map<String, EditText> slotFields = new HashMap<String, EditText>();
    /** The chosen version ("global" or "cn"), or null before the player chooses. */
    private String target;
    /** True once the payload shown in the field is a readable installer payload of the chosen target. */
    private boolean payloadOk;
    /** The two screens: the choice (Global / CN) and the form of the chosen version. */
    private ScrollView chooserPage, formPage;
    /** The form's heading, which names the chosen version. */
    private TextView formTitle;
    /** True while the form is shown rather than the choice screen. */
    private boolean onForm;
    /** True once the settings page for All files access has been opened in this run of the app, so it is not opened again and again when the player comes back without allowing it. */
    private boolean askedForFileAccess;

    /** Starts Python, builds both screens, restores the output folder and shows the choice screen. */
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);
        if (!Python.isStarted()) {
            Python.start(new AndroidPlatform(this));
        }
        prefs = getSharedPreferences("installer", MODE_PRIVATE);
        buildUi();
        buildChooser();
        outPath.setText(prefs.getString("out", "/storage/emulated/0/CeruleanEternity"));
        showChooser();
    }

    /**
     * Asks for All files access as soon as the app opens when it is missing, and uses it once it is there.
     * Without it Android hides every .apk, .xapk and .bbp file from the Browse lists and from the search for the installer data, so asking only when Start is pressed was too late.
     * Runs again each time the app comes back to the front, so it also picks up the permission the player has just allowed in the settings page.
     */
    @Override
    protected void onResume() {
        super.onResume();
        if (!haveFileAccess()) {
            if (!askedForFileAccess) {
                askedForFileAccess = true;
                Toast.makeText(this, "Allow \"All files access\" for this app, then come back.", Toast.LENGTH_LONG).show();
                startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + getPackageName())));
            }
            return;
        }
        try {
            keystore();          // moves a key an older build left in the private folder out to shared storage at once
        } catch (Exception e) {
            say("Could not move the signing key: " + e);
        }
        if (onForm && target != null && payloadPath.getText().toString().trim().isEmpty()) {
            chooseTarget(target);          // the installer data could not be searched for before the access was given
        }
    }

    /** `v` density-independent pixels as screen pixels. */
    private int dp(int v) {
        return (int) (v * getResources().getDisplayMetrics().density);
    }

    /** A text label for the form; `small` makes it the hint size. */
    private TextView label(String text, boolean small) {
        TextView t = new TextView(this);
        t.setText(text);
        t.setTextSize(small ? 12 : 15);
        t.setPadding(0, dp(small ? 0 : 10), 0, dp(2));
        return t;
    }

    /** A path field with a Browse button beside it. */
    private EditText pathRow(LinearLayout parent, final boolean file, String hint) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        final EditText field = new EditText(this);
        field.setSingleLine(true);
        field.setHint(hint);
        field.setTextSize(13);
        row.addView(field, new LinearLayout.LayoutParams(0, ViewGroup.LayoutParams.WRAP_CONTENT, 1));
        Button browse = new Button(this);
        browse.setText("Browse");
        browse.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                FileBrowser.pick(MainActivity.this, file, field.getText().toString().trim(), new FileBrowser.Picked() {
                    public void onPicked(String path) {
                        field.setText(path);
                        if (field == payloadPath) {
                            loadPayload();
                        }
                    }
                });
            }
        });
        row.addView(browse);
        parent.addView(row);
        return field;
    }

    /** Builds the form screen: payload, server, input rows, options, Start and the log. */
    private void buildUi() {
        ScrollView page = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setPadding(dp(14), dp(14), dp(14), dp(14));
        page.addView(box);
        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(android.view.Gravity.CENTER_VERTICAL);
        Button back = new Button(this);
        back.setText("< Back");
        back.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                goBack();
            }
        });
        header.addView(back);
        formTitle = label("", false);
        formTitle.setTextSize(20);
        formTitle.setPadding(dp(14), 0, 0, 0);
        header.addView(formTitle);
        box.addView(header);
        box.addView(label("Installer data (payload file; found by itself when it sits in Download)", true));
        payloadPath = pathRow(box, true, "payload_global.bbp");
        summary = label("Choose what to install above.", true);
        box.addView(summary);
        box.addView(label("1. Server address (empty = the default server of the installer data)", false));
        server = new EditText(this);
        server.setSingleLine(true);
        server.setTextSize(13);
        box.addView(server);
        box.addView(label("2. Your original game files", false));
        slotsBox = new LinearLayout(this);
        slotsBox.setOrientation(LinearLayout.VERTICAL);
        box.addView(slotsBox);
        box.addView(label("3. Options", false));
        RadioGroup mode = new RadioGroup(this);
        modeFull = new RadioButton(this);
        modeFull.setText("Full install (every file, 7-10 GB)");
        RadioButton update = new RadioButton(this);
        update.setText("Update (only the changed files, about 1 GB; all originals still needed)");
        mode.addView(modeFull);
        mode.addView(update);
        modeFull.setChecked(true);
        box.addView(mode);
        box.addView(label("Output folder", true));
        outPath = pathRow(box, false, "/storage/emulated/0/CeruleanEternity");
        box.addView(label("APK signing key (made on the first run; keep a copy of this file)", true));
        keyPath = pathRow(box, true, DEFAULT_KEY);
        keyPath.setText(prefs.getString("keystore", DEFAULT_KEY));
        ownManifest = new CheckBox(this);
        ownManifest.setText("I run my own server: also write its manifest files");
        box.addView(ownManifest);
        start = new Button(this);
        start.setText("Start");
        start.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                startRun();
            }
        });
        box.addView(start);
        busy = new ProgressBar(this, null, android.R.attr.progressBarStyleHorizontal);
        busy.setIndeterminate(true);
        busy.setVisibility(View.GONE);
        box.addView(busy);
        installApks = new Button(this);
        installApks.setText("Install the built APK(s)");
        installApks.setVisibility(View.GONE);
        installApks.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                installBuiltApks();
            }
        });
        box.addView(installApks);
        log = new TextView(this);
        log.setTextSize(11);
        log.setTypeface(android.graphics.Typeface.MONOSPACE);
        logScroll = new ScrollView(this);
        logScroll.addView(log);
        box.addView(logScroll, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, dp(260)));
        formPage = page;
    }

    /** Screen 1: two large buttons, one per Android version (the iPad build is made with the desktop installer). */
    private void buildChooser() {
        ScrollView page = new ScrollView(this);
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        box.setGravity(android.view.Gravity.CENTER_HORIZONTAL);
        box.setPadding(dp(24), dp(80), dp(24), dp(24));
        page.addView(box);
        TextView title = label("Cerulean Eternity installer", false);
        title.setTextSize(24);
        title.setGravity(android.view.Gravity.CENTER);
        box.addView(title);
        TextView question = label("Which version do you want to install?", true);
        question.setGravity(android.view.Gravity.CENTER);
        question.setPadding(0, dp(4), 0, dp(32));
        box.addView(question);
        box.addView(bigButton("Global", "global"));
        box.addView(bigButton("CN", "cn"));
        TextView note = label("The iPad build (hybrid iOS) is made with the desktop installer.", true);
        note.setGravity(android.view.Gravity.CENTER);
        note.setPadding(0, dp(32), 0, 0);
        box.addView(note);
        chooserPage = page;
    }

    /** One large choice button that opens the form of `choice`. */
    private Button bigButton(String text, final String choice) {
        Button b = new Button(this);
        b.setText(text);
        b.setTextSize(20);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(dp(320), dp(84));
        lp.setMargins(0, dp(10), 0, dp(10));
        b.setLayoutParams(lp);
        b.setOnClickListener(new View.OnClickListener() {
            public void onClick(View v) {
                chooseTarget(choice);
            }
        });
        return b;
    }

    private void showChooser() {
        onForm = false;
        setContentView(chooserPage);
    }

    /** Back from the form to the choice, but never while a run is going. */
    private void goBack() {
        if (onForm && start.isEnabled()) {
            showChooser();
        }
    }

    @Override
    public void onBackPressed() {
        if (onForm) {
            goBack();
        } else {
            super.onBackPressed();
        }
    }

    /** Appends a line to the log on the UI thread, keeping the last MAX_LOG_CHARS characters. */
    private void say(final String text) {
        runOnUiThread(new Runnable() {
            public void run() {
                String all = log.getText().toString() + text + "\n";
                log.setText(all.length() > MAX_LOG_CHARS ? all.substring(all.length() - MAX_LOG_CHARS) : all);
                logScroll.post(new Runnable() {
                    public void run() {
                        logScroll.fullScroll(View.FOCUS_DOWN);
                    }
                });
            }
        });
    }

    /** The folders searched for payload_<target>.bbp (the player normally drops it into Download, or next to the other inputs). */
    private static final String[] PAYLOAD_DIRS = {"/storage/emulated/0/Download", "/storage/emulated/0/Download/CE_inputs", "/storage/emulated/0/CeruleanEternity", "/storage/emulated/0"};

    /** The player chose what to install: show only that version's input rows, then use its remembered / found installer data. */
    private void chooseTarget(String chosen) {
        target = chosen;
        payloadOk = false;
        prefs.edit().putString("target", chosen).apply();
        try {
            showSlots(chosen);
        } catch (Exception e) {
            summary.setText("ERROR: " + e.getMessage());
            return;
        }
        String payload = prefs.getString("payload_" + chosen, "");
        if (payload.isEmpty() || !new File(payload).isFile()) {
            payload = Python.getInstance().getModule("android_main").callAttr("find_payload", chosen, new JSONArray(java.util.Arrays.asList(PAYLOAD_DIRS)).toString()).toString();
        }
        payloadPath.setText(payload);
        if (payload.isEmpty()) {
            summary.setText("No payload_" + chosen + ".bbp found in Download: choose it with Browse.");
        } else {
            loadPayload();
        }
        onForm = true;
        setContentView(formPage);
    }

    /** One path row per original input of the chosen version, with the paths used last time. */
    private void showSlots(String chosen) throws Exception {
        JSONObject info = new JSONObject(Python.getInstance().getModule("android_main").callAttr("slots", chosen).toString());
        formTitle.setText(info.getString("name"));
        slotsBox.removeAllViews();
        slotFields.clear();
        JSONArray slots = info.getJSONArray("slots");
        for (int i = 0; i < slots.length(); i++) {
            JSONObject slot = slots.getJSONObject(i);
            slotsBox.addView(label(slot.getString("title"), false));
            EditText field = pathRow(slotsBox, slot.getString("kind").equals("file"), slot.getString("kind").equals("file") ? "file (.apk / .xapk / .ipa)" : "folder");
            field.setText(prefs.getString("slot_" + chosen + "_" + slot.getString("key"), ""));
            slotFields.put(slot.getString("key"), field);
            slotsBox.addView(label(slot.getString("help"), true));
        }
    }

    /** Reads the payload in the field; it must be the installer data of the version chosen above. */
    private void loadPayload() {
        payloadOk = false;
        String path = payloadPath.getText().toString().trim();
        if (path.isEmpty() || target == null) {
            return;
        }
        try {
            PyObject module = Python.getInstance().getModule("android_main");
            JSONObject info = new JSONObject(module.callAttr("describe", path).toString());
            if (!info.getString("target").equals(target)) {
                summary.setText("That is the installer data for " + info.getString("name") + ", not for the version you chose: pick payload_" + target + ".bbp.");
                return;
            }
            summary.setText(info.getString("name") + ": " + info.getInt("files") + " files, default server " + info.getString("default_server")
                    + (info.getInt("apks") > 0 ? ", builds " + info.getInt("apks") + " APK(s)" : ""));
            server.setHint(info.getString("default_server"));
            prefs.edit().putString("payload_" + target, path).apply();
            payloadOk = true;
        } catch (Exception e) {
            summary.setText("This file is not an installer payload: " + e.getMessage());
        }
    }

    /**
     * The signing key file for this run (the field, else the default). An older build of this app kept its key in the private folder (lost on uninstall):
     * it is moved to the chosen place first, when nothing is there yet, so builds already made stay consistent with it.
     */
    private String keystore() throws java.io.IOException {
        String chosen = keyPath.getText().toString().trim();
        File key = new File(chosen.isEmpty() ? DEFAULT_KEY : chosen);
        File old = new File(getFilesDir(), "signing.pem");
        if (!key.exists() && old.isFile()) {
            key.getAbsoluteFile().getParentFile().mkdirs();
            java.nio.file.Files.copy(old.toPath(), key.toPath());
            say("Signing key moved out of the app's private folder to " + key.getAbsolutePath());
        }
        prefs.edit().putString("keystore", key.getAbsolutePath()).apply();
        return key.getAbsolutePath();
    }

    /** Whether the app may read and write real paths: below Android 11 the storage permission is enough, from 11 it needs All files access. */
    private boolean haveFileAccess() {
        return Build.VERSION.SDK_INT < 30 || Environment.isExternalStorageManager();
    }

    /** Checks the form, asks for All files access when missing, then runs the installer on a background thread. */
    private void startRun() {
        if (target == null || !payloadOk) {
            Toast.makeText(this, "Choose what to install, with its installer data, first.", Toast.LENGTH_SHORT).show();
            return;
        }
        if (!haveFileAccess()) {
            Toast.makeText(this, "Allow \"All files access\" for this app, then press Start again.", Toast.LENGTH_LONG).show();
            startActivity(new Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:" + getPackageName())));
            return;
        }
        final JSONObject args = new JSONObject();
        SharedPreferences.Editor saved = prefs.edit();
        try {
            JSONObject values = new JSONObject();
            for (Map.Entry<String, EditText> e : slotFields.entrySet()) {
                String v = e.getValue().getText().toString().trim();
                values.put(e.getKey(), v);
                saved.putString("slot_" + target + "_" + e.getKey(), v);
            }
            String payload = payloadPath.getText().toString().trim();
            String out = outPath.getText().toString().trim();
            saved.putString("payload_" + target, payload).putString("out", out).apply();
            args.put("payload", payload).put("values", values).put("out", out).put("mode", modeFull.isChecked() ? "full" : "update")
                    .put("server", server.getText().toString().trim()).put("own_manifest", ownManifest.isChecked())
                    .put("keystore", keystore()).put("work", getCacheDir().getAbsolutePath());
            File devKey = new File("/storage/emulated/0/CeruleanEternity_dev/key.bin");     // development only: a ready Lua key file instead of reading it from the game
            if (devKey.isFile()) {
                args.put("luakey", devKey.getAbsolutePath());
            }
            File devOnly = new File("/storage/emulated/0/CeruleanEternity_dev/only.txt");     // development only: build just the rows whose names start with these (space separated)
            if (devOnly.isFile()) {
                JSONArray only = new JSONArray();
                for (String part : new String(java.nio.file.Files.readAllBytes(devOnly.toPath()), "UTF-8").trim().split("\s+")) {
                    only.put(part);
                }
                args.put("only", only);
            }
        } catch (Exception e) {
            say("ERROR: " + e);
            return;
        }
        start.setEnabled(false);
        installApks.setVisibility(View.GONE);
        busy.setVisibility(View.VISIBLE);
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        say("Starting. Keep this app open until it says it is done.");
        new Thread(new Runnable() {
            public void run() {
                int code = 1;
                try {
                    PyObject module = Python.getInstance().getModule("android_main");
                    code = module.callAttr("run", args.toString(), new Listener()).toInt();
                } catch (Throwable t) {
                    say("ERROR: " + t);
                }
                final int result = code;
                runOnUiThread(new Runnable() {
                    public void run() {
                        busy.setVisibility(View.GONE);
                        start.setEnabled(true);
                        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
                        say(result == 0 ? "Done: all files written and checked." : "Finished with problems (code " + result + "): see the lines above.");
                        File apkDir = new File(outPath.getText().toString().trim(), "apk");
                        if (result == 0 && apkDir.isDirectory()) {
                            installApks.setVisibility(View.VISIBLE);
                        }
                    }
                });
            }
        }, "installer").start();
    }

    /** The progress sink the Python side calls (android_main.run's `listener`). */
    public class Listener {
        /** One progress line from the engine. */
        public void line(String text) {
            say(text);
        }
    }

    /** Hands the APKs of the output folder's apk subfolder to the system installer. */
    private void installBuiltApks() {
        try {
            ApkInstaller.install(this, new File(outPath.getText().toString().trim(), "apk"), new ApkInstaller.Log() {
                public void line(String text) {
                    say(text);
                }
            });
        } catch (Exception e) {
            say("ERROR: " + e);
        }
    }
}
