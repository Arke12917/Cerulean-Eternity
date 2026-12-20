# The desktop installer window (tkinter: Windows, macOS and Linux). It needs nothing but the engine's libraries, requirements.txt.
# Usage: python gui.py [--payload payload_global.bbp].
# The player first chooses what to install (Android or iOS, then the version), and the form for it then runs top to bottom.
# Its parts are the installer data (the payload, which names the target) and the server address (default = the payload's server).
# Then come the player's own original files (one row per input the target needs, each with a Browse button).
# Last are full install or update, the output folder and Start.
# The work is install.run() (install.py), run in a thread so the window stays alive. Its progress lines go to the log box.
# Everything the window decides is in plain functions (choices.py), so it can be tested without a display.
# The window never writes into the player's input folders: it only reads them and writes the output folder.
from typing import Any, Callable, Dict, List, Optional, Tuple
import argparse
import datetime
import multiprocessing
import os
import queue
import shutil
import sys
import tempfile
import threading
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import choices
import pcbuild
import theme

# Window sizes per page: the choice pages are small and the form is tall, because it holds the log.
PAGE_SIZES = {"home": "620x420", "versions": "620x420", "ios": "620x420", "form": "900x960"}
# The smallest size the window can be dragged to, in pixels, so no row is cut off.
MIN_SIZE = (560, 380)
# Milliseconds between two runs of the message pump that moves progress lines from the worker thread into the log.
PUMP_MS = 150
# Spacing of the progress bar's animation in milliseconds, and the width of the bar in pixels.
BAR_STEP_MS, BAR_LENGTH = 12, 300
# Widest value of the parallel-jobs spinner, and the width at which hint texts wrap.
MAX_JOBS, WRAP_WIDTH = 32, 620
# Bytes in a gigabyte as the disk-space message counts them.
GB = 1e9
# Where the player's APK signing key is kept when no other path is given (shown in the help text of the key row).
KEY_HELP = ("Kept and reused for every update (APKs signed with another key cannot be installed over the old one). "
            "Empty = ~/.cerulean_eternity/signing.pem, made on first use.")
# The modules the frozen build must contain, which --selftest imports one by one.
ENGINE_MODULES = ("install", "ops", "pools", "payload", "packpatch", "packfile", "plainbundle", "chunkdelta", "rawconfig", "composed", "addressfix", "urlfix", "apkbuild", "apksign",
                  "ziprecipe", "luakey", "servermanifest", "updatecheck", "iparecipe", "ipasign", "devicecopy", "devicewin", "axmledit", "ioscert", "choices", "pcbuild")
# Seconds the self-test waits for its worker process.
SELFTEST_TIMEOUT = 60


# The window. `root` is the Tk root; `payload_path` (optional) opens the form for that payload at once.
class App:
    # Builds all pages, shows the home page and, when a payload is given, loads it.
    # `index` is the loaded payload's index and `messages` carries log lines from the worker thread.
    # `vars` holds the form's values by name.
    def __init__(self, root: Any, payload_path: Optional[str] = None) -> None:
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk    # The tkinter modules, imported here so the engine can be used without a display.
        self.root = root    # The Tk root window.
        root.title("Cerulean Eternity installer")
        theme.apply_dark(root, ttk)
        theme.set_window_icon(root)
        self.index: Optional[Dict[str, Any]] = None    # The loaded payload's index, or None until one is loaded.
        self.messages: "queue.Queue[Tuple[str, Any]]" = queue.Queue()    # The progress lines and the end code that the worker thread queues for the window thread.
        self.vars: Dict[str, Any] = {}    # The form's values by name (Tk string variables).
        self.pages: Dict[str, Any] = {}    # The pages by name; one is shown at a time.
        self._var("target", "")
        self._home_page()
        self._versions_page()
        self._ios_page()
        self._build_form()
        root.after(PUMP_MS, self._pump)
        root.minsize(*MIN_SIZE)
        self.show("home")
        if payload_path:
            self.vars["payload"].set(payload_path)
            self.load_payload()

    # The form page, built once and filled for the chosen version.
    def _build_form(self) -> None:
        frame = self.ttk.Frame(self.root, padding=10)
        self.pages["form"] = frame
        self._form_header(frame)
        self._payload_section(frame)
        self._server_section(frame)
        self.slots_frame = self.ttk.LabelFrame(frame, text="2. Your original game files", padding=8)
        self.slots_frame.pack(fill="x", pady=6)
        self._options_section(frame)
        self._run_section(frame)

    # Makes the form value `name` (a Tk string variable) with a first value and returns it.
    def _var(self, name: str, value: str = "") -> Any:
        self.vars[name] = self.tk.StringVar(value=value)
        return self.vars[name]

    # One labelled row of the form: a text field, a Browse button and, under it, an optional hint.
    def _path_row(self, parent: Any, row: int, label: str, var: Any, command: Callable[[], None], helptext: Optional[str] = None) -> None:
        ttk = self.ttk
        ttk.Label(parent, text=label).grid(row=row, column=0, sticky="w", pady=2)
        ttk.Entry(parent, textvariable=var, width=70).grid(row=row, column=1, sticky="we", padx=4)
        ttk.Button(parent, text="Browse...", command=command).grid(row=row, column=2)
        if helptext:
            ttk.Label(parent, text=helptext, style="Muted.TLabel", wraplength=WRAP_WIDTH).grid(row=row + 1, column=1, columnspan=2, sticky="w")
        parent.columnconfigure(1, weight=1)

    # Shows one page (home / versions / ios / form) and sizes the window for it.
    def show(self, name: str) -> None:
        for page in self.pages.values():
            page.pack_forget()
        self.pages[name].pack(fill="both", expand=True)
        self.root.geometry(PAGE_SIZES[name])

    # A screen of large buttons: `buttons` is [(text, command)] and `back` (a page name) adds a Back button.
    # The buttons share one fixed width, so they are the same size whatever their text.
    def _choice_page(self, name: str, heading: str, question: str, buttons: List[Tuple[str, Callable[[], None]]], back: Optional[str] = None) -> None:
        ttk = self.ttk
        page = ttk.Frame(self.root, padding=30)
        self.pages[name] = page
        ttk.Label(page, text=heading, style="Title.TLabel").pack(pady=(10, 4))
        ttk.Label(page, text=question, style="Muted.TLabel").pack(pady=(0, 24))
        for text, command in buttons:
            ttk.Button(page, text=text, style="Big.TButton", width=24, command=command).pack(pady=8)
        if back:
            ttk.Button(page, text="Back", command=lambda: self.show(back)).pack(pady=(24, 0))

    # Screen 1: which platform.
    # The PC option is offered on Windows only, because the Monolith launcher it installs is a Windows program.
    def _home_page(self) -> None:
        buttons = [("Android", lambda: self.show("versions")), ("iOS (iPad / iPhone)", lambda: self.show("ios"))]
        if sys.platform == "win32":
            buttons.append(("PC (Windows)", lambda: self.choose(choices.PC_TARGET)))
        self._choice_page("home", "Cerulean Eternity installer", "What do you want to install?", buttons)

    # Screen 2 (Android only): which version.
    def _versions_page(self) -> None:
        self._choice_page("versions", "Android", "Which version?", [("Global", lambda: self.choose("global")), ("CN", lambda: self.choose("cn"))], back="home")

    # Screen 2 (iOS only): build the patched app and files, or copy the finished output folder to the connected device.
    def _ios_page(self) -> None:
        self._choice_page("ios", "iOS (iPad / iPhone)", "What would you like to do?",
                          [("Patch IPA and Files", lambda: self.choose("ios")), ("Move Files to Device", self.open_device_window)], back="home")

    # Opens the "Move Files to Device" window.
    # The game's folder on the USB-connected device, with drag and drop of the output folder (devicewin.py).
    def open_device_window(self) -> None:
        from tkinter import messagebox
        try:
            import devicewin
        except ImportError as e:
            messagebox.showerror("Installer", "This build cannot talk to a device (%s)." % e)
            return
        devicewin.DeviceWindow(self)

    # The top of the form: a Back button and which version this form is for.
    def _form_header(self, frame: Any) -> None:
        ttk = self.ttk
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=(0, 6))
        self.back = ttk.Button(bar, text="< Back", command=self.go_back)
        self.back.pack(side="left")
        self.form_title = ttk.Label(bar, text="", style="Title.TLabel")
        self.form_title.pack(side="left", padx=14)

    # Goes back to the choice screen the form came from, but not while a run is going.
    def go_back(self) -> None:
        if str(self.start.cget("state")) == "disabled":
            return
        self.show("ios" if self.vars["target"].get() == "ios" else "versions")

    # The installer data (payload) file of the chosen version, found by itself when it sits next to the program or in Downloads.
    def _payload_section(self, frame: Any) -> None:
        ttk = self.ttk
        box = ttk.LabelFrame(frame, text="Installer data", padding=8)
        box.pack(fill="x")
        self._path_row(box, 0, "Payload file", self._var("payload"), self.pick_payload)
        self.summary = ttk.Label(box, text="", style="Muted.TLabel")
        self.summary.grid(row=1, column=0, columnspan=3, sticky="w")

    # Step 1: the server address; empty means the payload's own, the default server.
    def _server_section(self, frame: Any) -> None:
        ttk = self.ttk
        box = ttk.LabelFrame(frame, text="1. Server address", padding=8)
        box.pack(fill="x", pady=6)
        ttk.Entry(box, textvariable=self._var("server"), width=40).grid(row=0, column=0, sticky="w")
        self.server_note = ttk.Label(box, text="(empty = the default server of the installer data)", style="Muted.TLabel")
        self.server_note.grid(row=0, column=1, sticky="w", padx=6)

    # The install type radio buttons and the output folder row.
    def _mode_rows(self, box: Any) -> None:
        ttk = self.ttk
        ttk.Label(box, text="Install type").grid(row=1, column=0, sticky="w")
        mode = ttk.Frame(box)
        mode.grid(row=1, column=1, columnspan=2, sticky="w")
        self._var("mode", "full")
        self.mode_rows = (mode,)    # The install type radio buttons, hidden for the PC option, which always writes everything.
        ttk.Radiobutton(mode, text="Full install (every file: the whole game folder, 7-10 GB)", variable=self.vars["mode"], value="full").pack(anchor="w")
        ttk.Radiobutton(mode, text="Update (only the changed files, about 1 GB; you still give all the originals)", variable=self.vars["mode"], value="update").pack(anchor="w")
        self._path_row(box, 2, "Output folder", self._var("out"), self.pick_out)

    # The parallel-jobs spinner with its tip, and the own-server check box.
    # The spinner and its tip share one row, so the tip does not widen the Browse column above.
    def _jobs_rows(self, box: Any) -> None:
        ttk = self.ttk
        ttk.Label(box, text="Parallel jobs").grid(row=4, column=0, sticky="w")
        self._var("jobs", str(max(1, (os.cpu_count() or 2) // 2)))
        jobs_row = ttk.Frame(box)
        jobs_row.grid(row=4, column=1, columnspan=2, sticky="w", padx=4)
        ttk.Spinbox(jobs_row, from_=1, to=MAX_JOBS, textvariable=self.vars["jobs"], width=5).pack(side="left")
        ttk.Label(jobs_row, text="How many files are rebuilt at the same time. Leave the default; use 1 only if the PC runs out of memory.",
                  style="Muted.TLabel").pack(side="left", padx=10)
        self._var("own_manifest", "0")
        ttk.Checkbutton(box, text="I run my own server: also write its manifest files (into <output>/server_manifest)", variable=self.vars["own_manifest"],
                        onvalue="1", offvalue="0").grid(row=5, column=0, columnspan=3, sticky="w")

    # Step 3: the options (install type, output folder, jobs, own server).
    # It also holds the Advanced box with the signing key and certificate rows.
    # The signing key row is not for the iOS build (no APK is made or signed there).
    # The certificate row only shows for "I run my own server".
    def _options_section(self, frame: Any) -> None:
        ttk = self.ttk
        box = ttk.LabelFrame(frame, text="3. Options", padding=8)
        box.pack(fill="x", pady=6)
        self._mode_rows(box)
        self._jobs_rows(box)
        self.advanced = ttk.LabelFrame(box, text="Advanced", padding=4)
        self.advanced.grid(row=6, column=0, columnspan=3, sticky="we", pady=4)
        self.key_box = ttk.Frame(self.advanced)
        self.key_box.grid(row=0, column=0, columnspan=3, sticky="we")
        self._path_row(self.key_box, 0, "APK signing key", self._var("keystore"), self.pick_keystore, KEY_HELP)
        self.cert_box = ttk.Frame(self.advanced)
        self.cert_box.grid(row=2, column=0, columnspan=3, sticky="we")
        self._path_row(self.cert_box, 0, "Server certificate (CN only)", self._var("cert"), self.pick_cert,
                       "A PEM file; empty = fetched from the server address when it is not the default server.")
        self.vars["own_manifest"].trace_add("write", lambda *_: self._toggle_cert())
        self.vars["target"].trace_add("write", lambda *_: self._toggle_cert())
        self._toggle_cert()

    # Shows only the Advanced rows that apply.
    # The signing key only when an installable APK is made (not for the iOS build, and not for the PC option, whose APK is only read),
    # the server certificate only while "I run my own server" is checked.
    # With no row to show the whole box is hidden.
    def _toggle_cert(self) -> None:
        key = self.vars["target"].get() not in ("ios", choices.PC_TARGET)
        cert = self.vars["own_manifest"].get() == "1"
        for visible, row in ((key, self.key_box), (cert, self.cert_box)):
            if visible:
                row.grid()
            else:
                row.grid_remove()
        if key or cert:
            self.advanced.grid()
        else:
            self.advanced.grid_remove()

    # The Start button, the progress bar, the status text and the log box.
    def _run_section(self, frame: Any) -> None:
        ttk = self.ttk
        d = theme.DARK
        bar = ttk.Frame(frame)
        bar.pack(fill="x", pady=4)
        self.start = ttk.Button(bar, text="Start", command=self.start_run)
        self.start.pack(side="left")
        self.progress = ttk.Progressbar(bar, mode="indeterminate", length=BAR_LENGTH)
        self.progress.pack(side="left", padx=10)
        self.status = ttk.Label(bar, text="")
        self.status.pack(side="left")
        text_frame = ttk.Frame(frame)
        text_frame.pack(fill="both", expand=True)
        self.log = self.tk.Text(text_frame, height=12, wrap="word", state="disabled", background=d["surface"], foreground=d["fg"], insertbackground=d["fg"],
                                selectbackground=d["accent"], relief="flat", highlightthickness=1, highlightbackground=d["off"], highlightcolor=d["off"])
        scroll = ttk.Scrollbar(text_frame, command=self.log.yview)
        self.log.configure(yscrollcommand=scroll.set)
        self.log.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

    # Asks for a file with the system dialog and puts it in the form value `name`; `types` are the file type filters.
    def _pick_file(self, name: str, types: List[Tuple[str, str]]) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(filetypes=types)
        if path:
            self.vars[name].set(path)

    # Asks for a folder with the system dialog and puts it in the form value `name`.
    def _pick_dir(self, name: str) -> None:
        from tkinter import filedialog
        path = filedialog.askdirectory()
        if path:
            self.vars[name].set(path)

    # Browse for the payload, then load it.
    def pick_payload(self) -> None:
        self._pick_file("payload", [("Installer payload", "*.bbp"), ("All files", "*.*")])
        self.load_payload()

    # The player chose a version.
    # Opens its form with only that version's input rows, drops a payload of another version and looks for the right one.
    def choose(self, target: str) -> None:
        self.vars["target"].set(target)
        self.form_title.configure(text=choices.TARGET_NAMES[target])
        self._show_slots(target)
        self.vars["mode"].set("full")
        for row in self.mode_rows:
            row.grid_remove() if target == choices.PC_TARGET else row.grid()
        if self.index is not None and self.index["target"] != choices.PAYLOAD_TARGET[target]:
            self.index = None
            self.vars["payload"].set("")
        if not self.vars["payload"].get().strip():
            found = choices.find_payload(target, choices.payload_dirs())
            if found:
                self.vars["payload"].set(found)
        self.show("form")
        if self.vars["payload"].get().strip():
            self.load_payload()
        else:
            self.summary.configure(text="No payload_%s.bbp found next to the program or in Downloads: choose it with Browse." % target)

    # One path row per original input of `target`; nothing until a target is chosen.
    def _show_slots(self, target: str) -> None:
        for child in self.slots_frame.winfo_children():
            child.destroy()
        if not target:
            return
        game_files = [("APK / XAPK / IPA", "*.apk *.xapk *.ipa *.zip"), ("All files", "*.*")]
        for i, (key, kind, title, helptext) in enumerate(choices.target_slots(target)):
            command = (lambda k=key: self._pick_dir(k)) if kind == "dir" else (lambda k=key: self._pick_file(k, game_files))
            self._path_row(self.slots_frame, i * 2, title, self.vars.setdefault(key, self.tk.StringVar()), command, helptext)

    # Browse for the output folder.
    def pick_out(self) -> None:
        self._pick_dir("out")

    # Browse for the APK signing key.
    def pick_keystore(self) -> None:
        self._pick_file("keystore", [("PEM key", "*.pem"), ("All files", "*.*")])

    # Browse for the server certificate.
    def pick_cert(self) -> None:
        self._pick_file("cert", [("PEM certificate", "*.pem *.crt *.cer"), ("All files", "*.*")])

    # Reads the payload named in the form and shows its summary.
    # A payload of another version than the one chosen is refused.
    # A payload opened with --payload (no version chosen yet) opens its own form.
    def load_payload(self) -> None:
        from tkinter import messagebox
        import payload as payload_mod
        path = self.vars["payload"].get().strip().strip('"')
        if not path:
            return
        try:
            self.index = payload_mod.Reader(path).index
        except Exception as e:
            self.index = None
            messagebox.showerror("Payload", "This file is not an installer payload:\n%s" % e)
            return
        target = self.index["target"]
        chosen = self.vars["target"].get()
        if chosen and choices.PAYLOAD_TARGET[chosen] != target:
            self.index = None
            self.summary.configure(text="That is the installer data for %s, but you chose %s: pick payload_%s.bbp."
                                   % (choices.TARGET_NAMES.get(target, target), choices.TARGET_NAMES[chosen], choices.PAYLOAD_TARGET[chosen]))
            return
        if not chosen:
            self.choose(target)
            return
        apks = ", builds %d APK(s)" % len(self.index["apks"]) if self.index.get("apks") else ""
        self.summary.configure(text="%s: %d files, default server %s%s" % (choices.TARGET_NAMES[chosen], len(self.index["rows"]), self.index.get("default_server"), apks))
        self.server_note.configure(text="(empty = %s)" % self.index.get("default_server"))

    # Appends one line to the log box.
    def log_line(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    # Moves what the worker thread queued into the window, on the tkinter thread, every PUMP_MS.
    # A "log" message is a progress line; any other is the end of the run with its exit code.
    def _pump(self) -> None:
        try:
            while True:
                kind, value = self.messages.get_nowait()
                if kind == "log":
                    self.log_line(value)
                else:
                    self.progress.stop()
                    self.start.configure(state="normal")
                    self.status.configure(text="Done: all files written and checked." if value == 0 else "Finished with problems (code %s): see the log." % value)
        except queue.Empty:
            pass
        self.root.after(PUMP_MS, self._pump)

    # Checks the form and starts the run in a worker thread; shows a message instead when something is missing.
    def start_run(self) -> None:
        from tkinter import messagebox
        if self.index is None:
            messagebox.showwarning("Installer", "Choose the installer data file for it first.")
            return
        target = self.vars["target"].get()
        values = {k: v.get() for k, v in self.vars.items()}
        lacking = choices.missing_slots(target, values)
        if lacking:
            messagebox.showwarning("Installer", "Still needed: " + ", ".join(lacking))
            return
        out = values.get("out", "").strip().strip('"')
        if not out:
            messagebox.showwarning("Installer", "Choose the output folder.")
            return
        ok, need, free = choices.free_space_ok(self.index, values["mode"], out, pcbuild.needed_bytes(0) if target == choices.PC_TARGET else 0)
        if not ok and not messagebox.askyesno("Disk space", "The output needs about %.1f GB and the drive has %.1f GB free. Continue anyway?" % (need / GB, free / GB)):
            return
        self.start.configure(state="disabled")
        self.status.configure(text="Working... (a full install takes a while)")
        self.progress.start(BAR_STEP_MS)
        manifest_dir = os.path.join(out, "server_manifest") if values.get("own_manifest") == "1" else None
        threading.Thread(target=self._work, args=(values, target, out, manifest_dir), daemon=True).start()

    # The worker thread: runs the engine on the form's values and queues its progress lines and, last, its exit code.
    # An error that escapes the engine is shown in the log and counts as exit code 1.
    def _work(self, values: Dict[str, str], target: str, out: str, manifest_dir: Optional[str]) -> None:
        work = tempfile.mkdtemp(prefix="bb_inputs_")
        code = 1
        try:
            inputs, apks, metadata = choices.engine_inputs(target, values, work)
            own = values.get("own_manifest") == "1"
            log = lambda t: self.messages.put(("log", t))  # noqa: E731
            engine = lambda dest: choices.run_install(values["payload"].strip().strip('"'), inputs, dest, values["mode"], int(values.get("jobs") or 1),  # noqa: E731
                                                      values.get("server", "").strip(), manifest_dir, apks, metadata, values.get("keystore", "").strip() or None,
                                                      (values.get("cert", "").strip() if own else "") or None, log)
            if target == choices.PC_TARGET:
                stamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
                code = pcbuild.build_pc(out, engine, values.get("criware_dir", "").strip().strip('"'), log, stamp)
            else:
                code = engine(out)
        except Exception as e:
            self.messages.put(("log", "ERROR: %s: %s" % (type(e).__name__, e)))
        finally:
            shutil.rmtree(work, ignore_errors=True)
            self.messages.put(("done", code))


# Checks a FROZEN build without opening the window and writes the result to `out_path`.
# It imports every engine module and checks the iPad copy libraries and the drag-and-drop files.
# Then it starts one worker process (the engine's parallel jobs).
# When `bundle` is a file it also opens it with UnityPy, whose data files must be inside the executable.
def selftest(out_path: str, bundle: Optional[str]) -> None:
    lines: List[str] = []
    try:
        for name in ENGINE_MODULES:
            __import__(name)
        lines.append("engine modules: ok")
        from pymobiledevice3.lockdown import create_using_usbmux  # noqa: F401
        from pymobiledevice3.services.house_arrest import HouseArrestService  # noqa: F401
        from pymobiledevice3.usbmux import list_devices  # noqa: F401
        import tkinterdnd2
        tkdnd = os.path.join(os.path.dirname(tkinterdnd2.__file__), "tkdnd")
        if not os.path.isdir(tkdnd):
            raise RuntimeError("tkdnd files missing from the build: " + tkdnd)
        lines.append("iPad copy libraries: ok")
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=1) as ex:
            lines.append("worker process: %s" % ex.submit(pow, 2, 10).result(timeout=SELFTEST_TIMEOUT))
        if bundle:
            import UnityPy
            env = UnityPy.load(bundle)
            lines.append("UnityPy %s: %d objects in %s" % (UnityPy.__version__, len(env.objects), os.path.basename(bundle)))
        lines.append("SELFTEST OK")
    except Exception:
        lines.append("SELFTEST FAILED")
        lines.append(traceback.format_exc())
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


# The entry point: runs the self-test when asked, else opens the window.
# The window is a TkinterDnD one when that library loads, so files can be dropped on it (the iOS "Move Files to Device" window).
# Otherwise it is a plain Tk.
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload")
    parser.add_argument("--selftest", metavar="RESULT_FILE", help="check this build (engine imports, worker process, UnityPy) and write the result to RESULT_FILE; no window")
    parser.add_argument("--selftest-bundle", help="an .ab file for --selftest to open with UnityPy")
    args = parser.parse_args()
    if args.selftest:
        selftest(args.selftest, args.selftest_bundle)
        return
    import tkinter as tk
    try:
        from tkinterdnd2 import TkinterDnD
        root = TkinterDnD.Tk()
    except Exception:
        root = tk.Tk()
    App(root, args.payload)
    root.mainloop()


if __name__ == "__main__":
    multiprocessing.freeze_support()
    main()
