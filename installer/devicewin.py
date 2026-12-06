# The "Move Files to Device" window of the desktop installer (iOS).
# It shows the game's folder on the USB-connected iPad / iPhone (the app's Documents folder, through devicecopy.py).
# It takes the installer's output folder by drag and drop, or by the "Add folder..." button when drag and drop is not available.
# Dropping a folder copies it into the folder being shown.
# The game's own folder picker can then choose it: Select folder, Black Beacon, the folder, Asset Files.
# That works because the picker only reads folders inside the game's container.
# All device work runs in worker threads, which talk to the window through a queue that the window polls.
# The tkinter library must only be touched from its own thread, which is why the queue is needed.
from typing import Any, Callable, List, Optional, Tuple
import os
import queue
import threading

import devicecopy
import ioscert

# Milliseconds between two runs of the queue poll: short enough to feel live, long enough to cost nothing.
POLL_MS = 150
# Milliseconds after Cancel before a call that did not answer is aborted.
CANCEL_ABORT_MS = 5000
# The progress bar runs from 0 to this value, so a fraction of the bytes maps to a whole number.
BAR_MAX = 1000
# Size and smallest size of the window in pixels, and the width at which the status texts wrap.
WINDOW_SIZE, WINDOW_MIN, WRAP_WIDTH = "640x560", (520, 420), 600
# A copy needs this fraction of the free space at most, so the device is never filled to the last byte.
FREE_SPACE_LIMIT = 0.98
# Units of a size text, in steps of 1024.
UNITS = ("B", "KB", "MB", "GB")
# Each size unit is this many of the one before.
BYTES_PER_UNIT = 1024

# A folder listing: (name, is a folder, size) per entry.
Rows = List[Tuple[str, bool, int]]


# The paths in a drag-and-drop event's data string; tkdnd wraps names with spaces in braces, which `tk.splitlist` undoes.
def parse_drop(tk: Any, data: str) -> List[str]:
    return [p for p in tk.splitlist(data) if p]


# A byte count as text, for example "1.5 MB".
def human(n: float) -> str:
    n = float(n)
    for unit in UNITS:
        if n < BYTES_PER_UNIT or unit == UNITS[-1]:
            return ("%.0f %s" if unit == "B" else "%.1f %s") % (n, unit)
        n /= BYTES_PER_UNIT
    return ""


# What the player does next, shown when a copy of the folder `name` finishes.
# `has_assets` says it holds the Asset Files folder the game's picker needs.
# `has_cert` says it holds the server certificate, which the device must trust once (README_iOS_certificate.txt).
def done_text(name: str, has_assets: bool, has_cert: bool = False) -> str:
    text = "Copied %s into the game's folder." % name
    if has_assets:
        text = "Copied. In the game: Select folder -> Black Beacon -> %s -> Asset Files -> Open." % name
    if has_cert:
        text += " Also, once: open %s from the Files app (On My iPad -> Black Beacon -> %s) and trust it, see %s." % (ioscert.CER_NAME, name, ioscert.README_NAME)
    return text


# The window. `app` is the installer's App, which provides tk, ttk and the root window.
class DeviceWindow:
    # Builds the window, starts the queue poll and connects to the device.
    # `busy` is set while a worker thread runs, `cancel` when the player pressed Cancel, `alive` until the window is closed.
    # `last` is the text shown when a copy ends.
    def __init__(self, app: Any) -> None:
        self.tk, self.ttk, self.root = app.tk, app.ttk, app.root    # The tkinter modules and the root window, taken from the installer's App so this window matches it.
        self.queue: "queue.Queue[Tuple[Callable[..., None], tuple]]" = queue.Queue()    # Where the worker threads leave work for the window thread.
        self.device: Optional[devicecopy.Device] = None    # The open connection, or None when there is none.
        self.busy = False    # True while a worker thread runs, to keep a second one from starting.
        self.cancel = False    # True after the player pressed Cancel; the copy checks it between chunks.
        self.alive = True    # False once the window is closed, which stops the poll loop.
        self.last = "Done."    # The text shown when the copy ends; each finished folder fills it in.
        self.path = devicecopy.ROOT    # The device folder being shown.
        self.win = self.tk.Toplevel(self.root)    # The window itself.
        self.win.title("Move files to the iPad")
        self.win.configure(background=self.root.cget("background"))
        self.win.geometry(WINDOW_SIZE)
        self.win.minsize(*WINDOW_MIN)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        body = self.ttk.Frame(self.win, padding=12)
        body.pack(fill="both", expand=True)
        self._build_top(body)
        self._build_list(body)
        self._build_drop(body)
        self._build_footer(body)
        self.win.after(POLL_MS, self.poll)
        self.connect()

    # The title, the Refresh button, the status line and the Up button with the current path.
    def _build_top(self, body: Any) -> None:
        ttk = self.ttk
        head = ttk.Frame(body)
        head.pack(fill="x")
        ttk.Label(head, text="Black Beacon on your iPad", style="Title.TLabel").pack(side="left")
        self.refresh_btn = ttk.Button(head, text="Refresh", command=self.connect)
        self.refresh_btn.pack(side="right")
        self.status = ttk.Label(body, text="Looking for the device...", style="Muted.TLabel", wraplength=WRAP_WIDTH)
        self.status.pack(fill="x", pady=(4, 8))
        bar = ttk.Frame(body)
        bar.pack(fill="x")
        self.up_btn = ttk.Button(bar, text="Up", width=5, command=self.go_up, state="disabled")
        self.up_btn.pack(side="left")
        self.where = ttk.Label(bar, text=self.path)
        self.where.pack(side="left", padx=8)

    # The folder list of the device with its scroll bar; a double click opens a folder.
    def _build_list(self, body: Any) -> None:
        ttk = self.ttk
        box = ttk.Frame(body)
        box.pack(fill="both", expand=True, pady=6)
        self.tree = ttk.Treeview(box, columns=("size",), selectmode="browse")
        self.tree.heading("#0", text="Name", anchor="w")
        self.tree.heading("size", text="Size", anchor="e")
        self.tree.column("#0", stretch=True, width=380)
        self.tree.column("size", width=100, anchor="e", stretch=False)
        scroll = ttk.Scrollbar(box, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self.open_selected)

    # The drop area; drag and drop is on only when the tkinterdnd2 library is loaded into this window.
    def _build_drop(self, body: Any) -> None:
        self.dnd = hasattr(self.win, "drop_target_register")
        hint = "Drag the installer's output folder here" if self.dnd else "Drag and drop is not available in this build: use Add folder..."
        self.drop = self.ttk.Label(body, text=hint, anchor="center", relief="groove", padding=14)
        self.drop.pack(fill="x", pady=(2, 6))
        if self.dnd:
            for widget in (self.win, self.tree, self.drop):
                widget.drop_target_register("DND_Files")
                widget.dnd_bind("<<Drop>>", self.on_drop)

    # The Add folder and Cancel copy buttons, the progress bar and the note line.
    def _build_footer(self, body: Any) -> None:
        ttk = self.ttk
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.add_btn = ttk.Button(row, text="Add folder...", command=self.pick_folder)
        self.add_btn.pack(side="left")
        self.cancel_btn = ttk.Button(row, text="Cancel copy", command=self.stop_copy, state="disabled")
        self.cancel_btn.pack(side="right")
        self.bar = ttk.Progressbar(body, mode="determinate", maximum=BAR_MAX)
        self.bar.pack(fill="x", pady=(8, 2))
        self.note = ttk.Label(body, text="The ipa / apk folders of the output are not copied: the game does not need them on the device.",
                              style="Muted.TLabel", wraplength=WRAP_WIDTH)
        self.note.pack(fill="x")

    # Runs what the worker threads queued, on the tkinter thread, every POLL_MS.
    def poll(self) -> None:
        try:
            while True:
                fn, args = self.queue.get_nowait()
                fn(*args)
        except queue.Empty:
            pass
        if self.alive:
            self.win.after(POLL_MS, self.poll)

    # Queues `fn(*args)` to run on the tkinter thread; worker threads use it instead of touching the window.
    def post(self, fn: Callable[..., None], *args: Any) -> None:
        self.queue.put((fn, args))

    # Turns the buttons on or off while a worker runs; Cancel copy is the one that is on only while busy.
    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        state = "disabled" if busy else "normal"
        for b in (self.add_btn, self.refresh_btn):
            b.configure(state=state)
        self.cancel_btn.configure(state="normal" if busy else "disabled")

    # (Re)connects to the first USB device and shows the game's folder.
    def connect(self) -> None:
        if self.busy:
            return
        self.set_busy(True)
        self.cancel_btn.configure(state="disabled")
        self.status.configure(text="Looking for the device... (unlock it and tap Trust if it asks)")
        threading.Thread(target=self._connect_work, daemon=True).start()

    # The worker of connect(): closes an old connection, opens a new one and posts the result.
    def _connect_work(self) -> None:
        try:
            if self.device is not None:
                self.device.close()
                self.device = None
            dev = devicecopy.Device()
            rows = dev.listdir(devicecopy.ROOT)
            free = dev.free_space()
            self.post(self._connected, dev, rows, free)
        except Exception as e:
            self.post(self._failed, str(e) or type(e).__name__)

    # Shows the connected device: its name, iOS version and free space, and the top folder.
    def _connected(self, dev: devicecopy.Device, rows: Rows, free: Optional[int]) -> None:
        self.device = dev
        self.path = devicecopy.ROOT
        self.status.configure(text="%s (iOS %s)%s" % (dev.name, dev.ios, "   -   %s free" % human(free) if free else ""))
        self.set_busy(False)
        self.show_rows(rows)

    # Shows why connecting failed and leaves only Refresh usable.
    def _failed(self, message: str) -> None:
        self.status.configure(text=message)
        self.tree.delete(*self.tree.get_children())
        self.set_busy(False)
        self.add_btn.configure(state="disabled")

    # Fills the list with `rows` and updates the path and the Up button.
    def show_rows(self, rows: Rows) -> None:
        self.tree.delete(*self.tree.get_children())
        for name, is_dir, size in rows:
            self.tree.insert("", "end", text=("[folder]  " if is_dir else "") + name, values=("" if is_dir else human(size),),
                             tags=("dir" if is_dir else "file", name))
        self.where.configure(text=self.path)
        self.up_btn.configure(state="normal" if self.path != devicecopy.ROOT else "disabled")

    # Lists the device folder `path` in a worker thread and shows it.
    def navigate(self, path: str) -> None:
        if self.busy or self.device is None:
            return
        self.set_busy(True)
        self.cancel_btn.configure(state="disabled")
        device = self.device

        # The worker: asks the device and posts the rows, or the reason it failed.
        def work() -> None:
            try:
                self.post(self._navigated, path, device.listdir(path))
            except devicecopy.DeviceLost as e:
                self.post(self._lost, str(e))
            except Exception as e:
                self.post(self._nav_failed, str(e))
        threading.Thread(target=work, daemon=True).start()

    # Shows the folder `path` that a navigate() listed.
    def _navigated(self, path: str, rows: Rows) -> None:
        self.path = path
        self.set_busy(False)
        self.show_rows(rows)

    # Shows why a folder could not be opened.
    def _nav_failed(self, message: str) -> None:
        self.set_busy(False)
        self.status.configure(text=message)

    # Opens the folder selected in the list; a file does nothing.
    def open_selected(self, _event: Any = None) -> None:
        sel = self.tree.selection()
        if not sel:
            return
        tags = self.tree.item(sel[0], "tags")
        if tags and tags[0] == "dir":
            self.navigate(self.path.rstrip("/") + "/" + tags[1])

    # Opens the parent folder, but never one above the game's Documents folder.
    def go_up(self) -> None:
        if self.path != devicecopy.ROOT:
            self.navigate(self.path.rsplit("/", 1)[0] or devicecopy.ROOT)

    # Asks for a folder with the system dialog and copies it.
    def pick_folder(self) -> None:
        from tkinter import filedialog
        path = filedialog.askdirectory(parent=self.win, title="Choose the installer's output folder")
        if path:
            self.start_copy([path])

    # A drop on the window starts a copy of the dropped paths.
    def on_drop(self, event: Any) -> Any:
        self.start_copy(parse_drop(self.root.tk, event.data))
        return event.action

    # The size and file count of `paths` together, and the free space; or None after a message when the copy cannot start.
    def _check_space(self, paths: List[str]) -> Optional[Tuple[int, int]]:
        from tkinter import messagebox
        assert self.device is not None
        files = size = 0
        for p in paths:
            f, s = self.device.plan(p)
            files, size = files + f, size + s
        free = self.device.free_space()
        if self.device.dead:
            self._lost(devicecopy.LOST_TEXT)
            return None
        if free is not None and size > free * FREE_SPACE_LIMIT:
            messagebox.showerror("Move files", "Not enough space on the device: %s needed, %s free." % (human(size), human(free)), parent=self.win)
            return None
        return files, size

    # Asks once (how much, where to), then copies every dropped folder or file into the folder being shown.
    def start_copy(self, paths: List[str]) -> None:
        from tkinter import messagebox
        if self.busy:
            self.note.configure(text="A copy is still running: wait for it to finish, or press Cancel copy first. The folder you dropped was not copied.")
            return
        if self.device is None:
            self.note.configure(text="No device connected: press Refresh (cable in, iPad unlocked and trusted), then drop the folder again.")
            return
        paths = [os.path.normpath(p) for p in paths if os.path.exists(p)]
        counted = self._check_space(paths) if paths else None
        if counted is None:
            return
        files, size = counted
        names = ", ".join(os.path.basename(p) for p in paths)
        question = ("Copy %s (%d files, %s) into %s on the device?\nA file that is already there with identical content is skipped, "
                    "so an interrupted copy can be repeated and an update only sends what changed." % (names, files, human(size), self.path))
        if not messagebox.askokcancel("Move files", question, parent=self.win):
            return
        self.cancel = False
        self.set_busy(True)
        self.bar.configure(value=0)
        threading.Thread(target=self._copy_work, args=(paths, self.path), daemon=True).start()

    # The worker of start_copy(): pushes each path into `dest`, then posts the new listing, or why it stopped.
    def _copy_work(self, paths: List[str], dest: str) -> None:
        device = self.device
        assert device is not None
        total_all = sum(device.plan(p)[1] for p in paths) or 1
        before = 0
        try:
            for p in paths:
                size_p = device.plan(p)[1]
                copied, skipped, sent, _base = device.push(p, dest, self._progress_for(before, total_all), lambda: self.cancel,
                                                           lambda text: self.post(self._status, text))
                before += size_p
                has_assets = os.path.isdir(os.path.join(p, "Asset Files"))
                has_cert = os.path.isfile(os.path.join(p, ioscert.CER_NAME))
                self.post(self._copied, os.path.basename(p), has_assets, has_cert, copied, skipped, sent)
            self.post(self._copy_done, dest, device.listdir(dest), None)
        except devicecopy.Cancelled:
            if device.dead:
                self.post(self._lost, "Cancelled. The connection to the iPad was reset: press Refresh, then drop the folder again to continue where it stopped.")
            else:
                self.post(self._copy_done, dest, self._safe_list(dest), "Cancelled. Drop the same folder again to continue where it stopped.")
        except devicecopy.DeviceLost as e:
            self.post(self._lost, str(e))
        except Exception as e:
            self.post(self._copy_done, dest, self._safe_list(dest), "Copy stopped: %s" % (str(e) or type(e).__name__))

    # The progress callback for a push that starts `before` bytes into a copy of `total_all` bytes in all.
    def _progress_for(self, before: int, total_all: int) -> devicecopy.ProgressFn:
        # Runs in the copy thread and hands the numbers to the window thread, with the bytes of the folders already copied added.
        def progress(n: int, tf: int, db: int, tb: int, name: str) -> None:
            self.post(self._progress, n, tf, before + db, total_all, name)
        return progress

    # The listing of the device folder `path`, or None when it cannot be read.
    def _safe_list(self, path: str) -> Optional[Rows]:
        try:
            assert self.device is not None
            return self.device.listdir(path)
        except Exception:
            return None

    # Shows what a slow step is doing (looking at a big folder on the device), where the progress text goes.
    def _status(self, text: str) -> None:
        self.note.configure(text=text)

    # The device stopped answering: drops the dead connection, says what to do and leaves only Refresh usable.
    def _lost(self, message: str) -> None:
        dev, self.device = self.device, None
        if dev is not None:
            threading.Thread(target=dev.close, daemon=True).start()
        self.set_busy(False)
        self.add_btn.configure(state="disabled")
        self.bar.configure(value=0)
        self.status.configure(text=message)
        self.note.configure(text="Connection lost. " + devicecopy.LOST_TEXT)

    # Shows the progress of the copy: the bar and "n / total files, bytes of bytes, current name".
    def _progress(self, n: int, total_files: int, done_bytes: int, total_bytes: int, name: str) -> None:
        self.bar.configure(value=BAR_MAX * done_bytes / max(total_bytes, 1))
        self.note.configure(text="%d / %d files in this folder, %s of %s   %s" % (n, total_files, human(done_bytes), human(total_bytes), name))

    # Remembers the text to show when the whole copy ends, for the folder `name` that was just copied.
    def _copied(self, name: str, has_assets: bool, has_cert: bool, copied: int, skipped: int, sent: int) -> None:
        self.last = "%s (%d files copied, %d already there, %s sent)" % (done_text(name, has_assets, has_cert), copied, skipped, human(sent))

    # The copy ended: shows the result text (`error` when it stopped early).
    # It also shows the new listing of `dest` when that is the folder being shown.
    def _copy_done(self, dest: str, rows: Optional[Rows], error: Optional[str]) -> None:
        self.set_busy(False)
        self.bar.configure(value=0 if error else BAR_MAX)
        self.note.configure(text=error or self.last)
        if rows is not None and dest == self.path:
            self.show_rows(rows)

    # Cancel: the copy stops between two files or chunks.
    # When the device does not answer in time, the call in progress is aborted.
    # The connection must then be made again with Refresh.
    def stop_copy(self) -> None:
        self.cancel = True
        self.note.configure(text="Cancelling...")
        self.win.after(CANCEL_ABORT_MS, self._cancel_watchdog)

    # Aborts the call in progress when Cancel was pressed and the copy is still running after CANCEL_ABORT_MS.
    def _cancel_watchdog(self) -> None:
        if self.alive and self.busy and self.cancel and self.device is not None:
            self.device.abort()

    # Closes the window; a copy in progress is cancelled first and the connection is released.
    def close(self) -> None:
        self.cancel = True
        self.alive = False
        dev, self.device = self.device, None
        if dev is not None:
            threading.Thread(target=dev.close, daemon=True).start()
        self.win.destroy()
