# Copies files into the game's folder on a USB-connected iPad / iPhone. There is no window code here: the window is devicewin.py.
# The game (Black Beacon, hybrid iOS build) has UIFileSharingEnabled = true.
# So iOS offers its Documents folder over USB through the same "file sharing" channel that iTunes, Finder and 3uTools use.
# That is the lockdown service com.apple.mobile.house_arrest, then AFC. pymobiledevice3 speaks the protocol in pure Python.
# This is how the installer's output folder gets into the game's own container without Safari, iCloud or the Files app.
# The game's folder picker can then choose it, because the picker only reads folders inside its own container.
# Device() connects to the first USB device and opens the game's Documents folder.
# Device.listdir(p) gives [(name, is_dir, size)] of a folder, with paths that start with "/Documents".
# Device.push(...) copies a folder or file in, with progress and cancel. Device.close() releases the connection.
# A file already on the device is skipped only when its size AND its SHA-1 (computed on the device) match the local file.
# So an updated file that kept its size is still replaced, and an interrupted copy resumes.
# Windows needs Apple's USB service, which comes with iTunes or the "Apple Devices" app from the Microsoft Store.
# 3uTools brings its own service.
# macOS has it built in, and Linux needs usbmuxd.
# macOS has it built in, and Linux needs usbmuxd.
# Every failure the player can fix is raised as DeviceError with a sentence that says what to do.
from typing import Any, Awaitable, Callable, Dict, Iterator, List, Optional, Tuple
import asyncio
import concurrent.futures
import hashlib
import os
import posixpath
import threading

# The hybrid iOS app: the CN-AP 1.2.230 app that carries the Global content.
BUNDLE_ID = "com.tiancity.blackbeacon.ap"
# What the file-sharing channel calls the app's Documents folder.
ROOT = "/Documents"
# Bytes per AFC write: 4 MB is large enough to keep the USB link busy and small enough for Cancel to react quickly.
CHUNK = 4 << 20
# Output sub-folders that are installers for the PC or phone, not game files, so they are not copied to the device.
SKIP_DIRS = ("ipa", "apk")
# Seconds one device call (a folder listing, one 4 MB write ...) may take before the device counts as lost.
OP_TIMEOUT = 60
# Seconds the device may take to hash one big file: the largest game file is about 110 MB.
HASH_TIMEOUT = 180
# Seconds a clean close may take, and the longer limit for the call that waits for it.
CLOSE_TIMEOUT, CLOSE_WAIT = 5, 8
# Seconds the connection may take to be made, over the pairing wait itself (the device can ask the player to tap Trust).
CONNECT_MARGIN = 30
# A listing of a big folder reports progress every this many entries: a folder of 20,000 files takes a while, one stat call each.
LIST_TICK = 100
# Value of the status of a pymobiledevice3 stat for a folder.
DIR_FORMAT = "S_IFDIR"
# The sentence shown when the connection is lost.
LOST_TEXT = ("The connection to the iPad was lost (cable, the iPad locked or asleep, or the game closed). "
             "Unplug and replug the cable, unlock the iPad, press Refresh and drop the folder again: files that are already on the iPad are skipped.")
# Shown when no device is connected.
NO_DEVICE_TEXT = "No iPad / iPhone found. Connect it with a cable, unlock it, and tap Trust on the device if it asks."
# Shown when Apple's USB service (usbmuxd) cannot be reached.
NO_SERVICE_TEXT = "Apple's USB service was not found. On Windows install iTunes or the \"Apple Devices\" app from the Microsoft Store (or 3uTools), then try again."
# Shown when the device has not trusted this computer.
NOT_TRUSTED_TEXT = "The device has not trusted this computer. Unlock it and tap \"Trust\" (then enter the passcode), then press Refresh."
# Shown when the game is not installed on the device.
NO_APP_TEXT = "Black Beacon (the hybrid iOS app) is not installed on this device. Install the patched IPA first, then try again."
# Exception class names of pymobiledevice3 that mean "no usbmuxd", "no device" and "not trusted".
# Matched by name because the library is only imported when a device is used.
NO_SERVICE_NAMES = ("ConnectionFailedToUsbmuxdError", "MuxException")
# Exception class names of pymobiledevice3 that mean no device is connected.
NO_DEVICE_NAMES = ("NoDeviceConnectedError", "DeviceNotFoundError")
# Exception class names of pymobiledevice3 that mean the device has not trusted this computer.
NOT_TRUSTED_NAMES = ("NotTrustedError", "PairingDialogResponsePendingError", "UserDeniedPairingError", "NotPairedError", "PasswordRequiredError", "InvalidHostIDError")

# A progress callback: (files done, files total, bytes done, bytes total, current file name).
ProgressFn = Callable[[int, int, int, int, str], None]


# A problem the player can act on; str(e) is the sentence to show.
class DeviceError(Exception):
    pass


# The device stopped answering (cable pulled, device locked or asleep, USB hiccup).
# The connection is unusable, so the player has to reconnect with the window's Refresh.
class DeviceLost(DeviceError):
    pass


# The player pressed Cancel during a copy.
class Cancelled(Exception):
    pass


# Turns a pymobiledevice3 or socket exception into a DeviceError with a sentence for the player.
# An exception we do not know comes back unchanged.
def friendly(exc: BaseException) -> BaseException:
    name = type(exc).__name__
    text = str(exc)
    if isinstance(exc, DeviceError):
        return exc
    if isinstance(exc, (ConnectionError, EOFError, TimeoutError, asyncio.IncompleteReadError)):
        return DeviceLost(LOST_TEXT)
    if name in NO_SERVICE_NAMES or "usbmuxd" in text.lower():
        return DeviceError(NO_SERVICE_TEXT)
    if name in NO_DEVICE_NAMES:
        return DeviceError(NO_DEVICE_TEXT)
    if name in NOT_TRUSTED_NAMES:
        return DeviceError(NOT_TRUSTED_TEXT)
    if name == "AppNotInstalledError" or "ApplicationLookupFailed" in text or "InstallationLookupFailed" in text:
        return DeviceError(NO_APP_TEXT)
    if name == "AfcException" and "PERM_DENIED" in text:
        return DeviceError("The device refused access to that folder (%s)." % text.split("for file:")[-1].strip(" ."))
    return exc


# One connection to the game's Documents folder.
# Its calls block, so a GUI worker thread can use them; an event loop runs in a private thread.
class Device:
    # Connects to the first USB device (or the one with `serial`).
    # It waits up to `pair_timeout` seconds for the player to tap Trust.
    # `dead` is set when a call timed out or was aborted, because the connection cannot be trusted after that.
    # `_fut` is the call in progress.
    def __init__(self, serial: Optional[str] = None, pair_timeout: int = 60) -> None:
        self.loop = asyncio.new_event_loop()    # The event loop that runs every device call: the library is async, and a private loop lets the callers block.
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)    # The thread that runs the loop; a daemon, so a forgotten connection cannot keep the program alive.
        self.thread.start()
        self.afc: Any = None    # The AFC file service of the app's Documents folder; set once the device is open.
        self.name = ""    # The device's name, shown in the window.
        self.ios = ""    # The device's iOS version, shown in the window.
        self.dead = False    # True once a call timed out or was aborted, because the connection cannot be trusted after that.
        self._fut: Optional[concurrent.futures.Future] = None    # The call in progress, so abort() can cancel it.
        try:
            self._call(self._open(serial, pair_timeout), timeout=pair_timeout + CONNECT_MARGIN)
        except BaseException as e:
            self.close()
            raise friendly(e) from e

    # Runs a coroutine on the private loop and waits for it.
    # `timeout` bounds the whole call, and a device that never answers raises DeviceLost.
    # The method abort() from another thread ends it with Cancelled.
    def _call(self, coro: Awaitable[Any], timeout: Optional[float] = None) -> Any:
        if self.dead:
            coro.close()  # type: ignore[attr-defined]
            raise DeviceLost(LOST_TEXT)
        fut: concurrent.futures.Future = asyncio.run_coroutine_threadsafe(coro, self.loop)  # type: ignore[arg-type]
        self._fut = fut
        try:
            return fut.result(timeout)
        except concurrent.futures.CancelledError:
            raise Cancelled() from None
        except concurrent.futures.TimeoutError:
            fut.cancel()
            self.dead = True
            raise DeviceLost(LOST_TEXT) from None
        finally:
            self._fut = None

    # One device call inside a coroutine.
    # A device that stops answering raises DeviceLost after `timeout` seconds (OP_TIMEOUT by default) instead of waiting forever.
    async def _op(self, coro: Awaitable[Any], timeout: Optional[float] = None) -> Any:
        timeout = OP_TIMEOUT if timeout is None else timeout
        try:
            return await asyncio.wait_for(coro, timeout)
        except asyncio.TimeoutError:
            self.dead = True
            raise DeviceLost(LOST_TEXT) from None

    # Gives up on the call in progress at once, for the Cancel button when the device does not react.
    # The connection is unusable afterwards, so the player has to reconnect.
    def abort(self) -> None:
        self.dead = True
        fut = self._fut
        if fut is not None:
            fut.cancel()

    # Finds the USB device, pairs with it and opens the app's Documents folder.
    # The library pymobiledevice3 is imported here, as only a device needs it.
    async def _open(self, serial: Optional[str], pair_timeout: int) -> None:
        from pymobiledevice3.lockdown import create_using_usbmux
        from pymobiledevice3.services.house_arrest import HouseArrestService
        from pymobiledevice3.usbmux import list_devices
        devices = [d for d in await list_devices() if d.connection_type == "USB"]
        if not devices:
            raise DeviceError(NO_DEVICE_TEXT)
        lockdown = await create_using_usbmux(serial=serial or devices[0].serial, connection_type="USB", pair_timeout=pair_timeout)
        self.ios = str(lockdown.product_version)
        try:
            self.name = str(await lockdown.get_value(key="DeviceName"))
        except Exception:
            self.name = "iPad / iPhone"
        self.afc = await self._op(HouseArrestService.create(lockdown, BUNDLE_ID, documents_only=True))
        await self._op(self.afc.listdir(ROOT))

    # [(name, is_dir, size)] of the device folder `path`, folders first then by name.
    def listdir(self, path: str = ROOT) -> List[Tuple[str, bool, int]]:
        try:
            return self._call(self._listdir(path))
        except Exception as e:
            raise friendly(e) from e

    # The same listing inside a coroutine; `tick(done, total)` is called every LIST_TICK entries.
    # An entry that cannot be read counts as an empty file, but a lost device stops the listing.
    async def _listdir(self, path: str, tick: Optional[Callable[[int, int], None]] = None) -> List[Tuple[str, bool, int]]:
        rows: List[Tuple[str, bool, int]] = []
        names = [n for n in await self._op(self.afc.listdir(path)) if n not in (".", "..")]
        for i, name in enumerate(names, 1):
            try:
                st = await self._op(self.afc.stat(posixpath.join(path, name)))
                is_dir = st.get("st_ifmt") == DIR_FORMAT
                size = int(st.get("st_size", 0))
            except DeviceLost:
                raise
            except Exception:
                is_dir, size = False, 0
            rows.append((name, is_dir, size))
            if tick and i % LIST_TICK == 0:
                tick(i, len(names))
        rows.sort(key=lambda r: (not r[1], r[0].lower()))
        return rows

    # The free bytes on the device's data volume, or None when it cannot be told.
    def free_space(self) -> Optional[int]:
        try:
            info = self._call(self._op(self.afc.get_device_info()))
            return int(info.get("FSFreeBytes"))
        except Exception:
            return None

    # What push() would copy from `local`: (files, bytes), skipping the output's ipa and apk folders.
    def plan(self, local: str) -> Tuple[int, int]:
        files, size = 0, 0
        for path, _rel in walk(local):
            files += 1
            size += os.path.getsize(path)
        return files, size

    # Copies the folder `local` (as remote_dir/<its name>) or the file `local` (into remote_dir).
    # Returns (files copied, files skipped, bytes sent, remote path).
    # `progress(done_files, total_files, done_bytes, total_bytes, current_name)` reports the copy.
    # `cancel()` returning True stops it.
    # `status(text)` says what a slow step is doing, for example looking at a big folder on the device.
    # A device that stops answering raises DeviceLost after OP_TIMEOUT seconds.
    def push(self, local: str, remote_dir: str = ROOT, progress: Optional[ProgressFn] = None, cancel: Optional[Callable[[], bool]] = None,
             status: Optional[Callable[[str], None]] = None) -> Tuple[int, int, int, str]:
        try:
            return self._call(self._push(local, remote_dir, progress, cancel, status))
        except (Cancelled, DeviceLost):
            raise
        except Exception as e:
            raise friendly(e) from e

    # The names and sizes already in the device folder `folder`, listed once and kept in `listed`.
    # An unreadable folder counts as empty, which only means every file in it is copied again.
    async def _already_there(self, folder: str, listed: Dict[str, Dict[str, int]], status: Optional[Callable[[str], None]]) -> Dict[str, int]:
        if folder in listed:
            return listed[folder]
        where = posixpath.basename(folder)
        tick = None
        if status:
            status("Looking at what is already in %s on the iPad..." % where)
            tick = lambda i, n: status("Looking at what is already in %s on the iPad: %d / %d..." % (where, i, n))  # noqa: E731
        try:
            listed[folder] = {r[0]: r[2] for r in await self._listdir(folder, tick)}
        except DeviceLost:
            raise
        except Exception:
            listed[folder] = {}
        return listed[folder]

    # Writes the local file `path` to the device file `remote`; returns the bytes sent.
    # A lost device cannot close the file, so that wait is skipped.
    async def _send_file(self, path: str, remote: str, cancel: Optional[Callable[[], bool]]) -> int:
        sent = 0
        handle = await self._op(self.afc.fopen(remote, "w"))
        try:
            for chunk in _chunks(path, cancel):
                await self._op(self.afc.fwrite(handle, chunk))
                sent += len(chunk)
        finally:
            if not self.dead:
                await self._op(self.afc.fclose(handle))
        return sent

    # The coroutine behind push().
    # Walks the local files in order, skips those already on the device with the same content and sends the rest.
    async def _push(self, local: str, remote_dir: str, progress: Optional[ProgressFn], cancel: Optional[Callable[[], bool]],
                    status: Optional[Callable[[str], None]] = None) -> Tuple[int, int, int, str]:
        local = os.path.abspath(local)
        items = list(walk(local))
        total_files, total_bytes = len(items), sum(os.path.getsize(p) for p, _ in items)
        base = posixpath.join(remote_dir, os.path.basename(local)) if os.path.isdir(local) else remote_dir
        made: set = set()
        listed: Dict[str, Dict[str, int]] = {}
        copied = skipped = sent = done_bytes = 0
        for n, (path, rel) in enumerate(items, 1):
            if cancel and cancel():
                raise Cancelled()
            remote = posixpath.join(base, rel) if rel else base
            folder, fname = posixpath.split(remote)
            await self._ensure_dir(folder, made)
            there = await self._already_there(folder, listed, status)
            size = os.path.getsize(path)
            if there.get(fname) == size and await self._same_content(remote, path, cancel):
                skipped += 1
            else:
                sent += await self._send_file(path, remote, cancel)
                copied += 1
            done_bytes += size
            if progress:
                progress(n, total_files, done_bytes, total_bytes, rel or fname)
        return copied, skipped, sent, base

    # True when the device file `remote` has the same SHA-1 as the local file `path`.
    # The device hashes it itself, so nothing is downloaded.
    # A file that cannot be hashed counts as different, so it is copied again.
    async def _same_content(self, remote: str, path: str, cancel: Optional[Callable[[], bool]]) -> bool:
        try:
            remote_sha1 = await self._op(self.afc.get_file_hash(remote), HASH_TIMEOUT)
        except DeviceLost:
            raise
        except Exception:
            return False
        h = hashlib.sha1()
        for chunk in _chunks(path, cancel):
            h.update(chunk)
        return h.digest() == bytes(remote_sha1)

    # Creates the device folder `folder` and its parents below ROOT, once each (`made` remembers them).
    # A failure is only an error when the folder does not exist afterwards.
    async def _ensure_dir(self, folder: str, made: set) -> None:
        if folder in made or folder in (ROOT, "/", ""):
            return
        await self._ensure_dir(posixpath.dirname(folder), made)
        try:
            await self._op(self.afc.makedirs(folder))
        except DeviceLost:
            raise
        except Exception:
            if not await self._op(self.afc.exists(folder)):
                raise
        made.add(folder)

    # Deletes a file or folder on the device (used by the tests).
    def remove(self, remote: str) -> None:
        self._call(self._op(self.afc.rm(remote, force=True)))

    # Releases the connection.
    # A call still in progress (the window was closed during a copy) is aborted first.
    # A graceful close would queue behind it.
    # A lost device is not waited for.
    def close(self) -> None:
        if self._fut is not None:
            self.abort()
        else:
            try:
                if self.afc is not None and not self.dead:
                    self._call(self._op(self.afc.aclose(), CLOSE_TIMEOUT), timeout=CLOSE_WAIT)
            except Exception:
                pass
        self.loop.call_soon_threadsafe(self.loop.stop)


# The chunks of the local file `path` of at most CHUNK bytes each.
# A `cancel()` that returns True raises Cancelled before the next one.
def _chunks(path: str, cancel: Optional[Callable[[], bool]]) -> Iterator[bytes]:
    with open(path, "rb") as fh:
        while True:
            if cancel and cancel():
                raise Cancelled()
            chunk = fh.read(CHUNK)
            if not chunk:
                return
            yield chunk


# (absolute path, path relative to `local` with / separators) for every file below `local`, in a stable order.
# The ipa and apk folders at the top level of a folder with an "Asset Files" sub-folder (an installer output) are skipped.
# A single file gives (file, "").
def walk(local: str) -> Iterator[Tuple[str, str]]:
    if os.path.isfile(local):
        yield local, ""
        return
    is_output = os.path.isdir(os.path.join(local, "Asset Files"))
    for folder, dirs, files in os.walk(local):
        dirs.sort()
        if is_output and os.path.abspath(folder) == local:
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for f in sorted(files):
            path = os.path.join(folder, f)
            yield path, os.path.relpath(path, local).replace(os.sep, "/")
