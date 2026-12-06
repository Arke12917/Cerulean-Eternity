# Tests the installer engine (installer/) with made-up files.
# They cover the delta format, the APK recipe and merge, the APK signature and the payload file.
# They also cover the iOS certificate step, the copy to an iPad (with a made-up device) and a small whole install.

import asyncio
import hashlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

import support  # noqa: F401  (puts the server code on the import path)

INSTALLER = os.path.join(support.ROOT, "installer")
if INSTALLER not in sys.path:
    sys.path.insert(0, INSTALLER)

import apkbuild
import axmledit
import chunkdelta
import choices
import devicecopy
import install
import payload
import plainbundle
import ziprecipe

try:
    import apksign
    import ioscert
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    HAS_CRYPTO = True
except ImportError:    # the engine's libraries are not installed (installer/requirements.txt), so the tests that need them are skipped
    HAS_CRYPTO = False

try:
    import UnityPy  # noqa: F401
    HAS_UNITYPY = True
except ImportError:    # the engine builds bundle rows with UnityPy, so a whole install cannot run without it
    HAS_UNITYPY = False

NO_CRYPTO = "the cryptography library is not installed"
NO_UNITYPY = "the UnityPy library is not installed"
# The start and end of a made-up text, so a delta has something to copy from the base.
LONG_TEXT = b"the quick brown fox jumps over the lazy dog. " * 40


# The bytes of a small Android binary manifest: a root <manifest> element with these (name, value) attributes; a value is text or a number.
# It follows the real layout: the file header, a string pool, then one start-element chunk.
def make_axml(attrs):
    names = ["manifest"] + [name for name, _ in attrs] + [value for _, value in attrs if isinstance(value, str)]
    pool_data, offsets = b"", []
    for text in names:
        offsets.append(len(pool_data))
        pool_data += struct.pack("<H", len(text)) + text.encode("utf-16-le") + b"\x00\x00"
    pool_data += b"\x00" * (-len(pool_data) % 4)
    strings_start = 28 + 4 * len(names)
    pool = struct.pack("<HHIIIIII", 1, 28, strings_start + len(pool_data), len(names), 0, 0, strings_start, 0)
    pool += b"".join(struct.pack("<I", o) for o in offsets) + pool_data
    records = b""
    for name, value in attrs:
        if isinstance(value, str):
            records += struct.pack("<IIIHBBI", 0xFFFFFFFF, names.index(name), names.index(value), 8, 0, 3, names.index(value))
        else:
            records += struct.pack("<IIIHBBI", 0xFFFFFFFF, names.index(name), 0xFFFFFFFF, 8, 0, 16, value)
    element = struct.pack("<HHIII", 0x0102, 16, 36 + len(records), 1, 0xFFFFFFFF) + struct.pack("<II", 0xFFFFFFFF, 0)
    element += struct.pack("<HHHHHH", 20, 20, len(attrs), 0, 0, 0) + records
    body = pool + element
    return struct.pack("<HHI", 3, 8, 8 + len(body)) + body


# A zip file in memory with `entries` ({name: bytes}); `stored` names are stored without compression.
def make_zip(entries, stored=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(zipfile.ZipInfo(name, (2020, 1, 1, 0, 0, 0)), data, zipfile.ZIP_STORED if name in stored else zipfile.ZIP_DEFLATED)
    return buf.getvalue()


# Writes bytes to a file and returns its path.
def write_file(folder, name, data):
    path = os.path.join(folder, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)
    return path


# Tests the delta format that every patched file of the installer is built with.
class ChunkDeltaTests(unittest.TestCase):
    # A delta of a changed text builds the new text from the old one and is much smaller than it.
    def test_roundtrip_is_small(self):
        base = LONG_TEXT
        target = base[:300] + b"CHANGED BYTES" + base[300:]
        delta = chunkdelta.make(base, target)
        self.assertEqual(chunkdelta.apply(base, delta), target)
        self.assertLess(len(delta), len(target) // 4)

    # A delta applied to another base is refused, never turned into a wrong file.
    def test_wrong_base_is_refused(self):
        delta = chunkdelta.make(LONG_TEXT, LONG_TEXT + b"x")
        with self.assertRaises(chunkdelta.DeltaError):
            chunkdelta.apply(LONG_TEXT + b"y", delta)


# Tests the plain bundle container and the payload file.
class ContainerTests(unittest.TestCase):
    # A bundle written from nodes reads back as the same nodes and header.
    def test_plain_bundle_roundtrip(self):
        nodes = [("CAB-1", 4, b"serialized"), ("CAB-1.resS", 0, b"stream data")]
        data = plainbundle.write_plain(8, "5.x.x", "2021.3.7f1", nodes, 0)
        header, read = plainbundle.read_plain(data)
        self.assertEqual(read, nodes)
        self.assertEqual((header["version"], header["unity_rev"]), (8, "2021.3.7f1"))
        self.assertEqual(plainbundle.write_plain(8, "5.x.x", "2021.3.7f1", read, header["block_flags"]), data)

    # A payload keeps its blobs once each, and enc / dec turn bytes into blob references and back.
    def test_payload_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "p.bbp")
            writer = payload.Writer(path)
            row = payload.enc(writer, {"k": "ship", "b": b"same", "again": [b"same", b"other"]})
            writer.close({"target": "global", "rows": {"a.ab": row}})
            self.assertEqual(writer.n, 2)
            reader = payload.Reader(path)
            try:
                self.assertEqual(payload.dec(reader, reader.index["rows"]["a.ab"]), {"k": "ship", "b": b"same", "again": [b"same", b"other"]})
            finally:
                reader.close()


# Tests the binary manifest editor and the merge of an APK's splits.
class ApkMergeTests(unittest.TestCase):
    # The root attributes can be read, and a dropped one is gone while the others keep their values.
    def test_axml_drop_attribute(self):
        data = make_axml([("package", "com.example.game"), ("requiredSplitTypes", "base__abi"), ("versionCode", 7)])
        self.assertEqual(axmledit.root_attr(data, "requiredSplitTypes"), "base__abi")
        self.assertEqual(axmledit.root_attr(data, "versionCode"), "7")
        edited = axmledit.drop_root_attrs(data, {"requiredSplitTypes"})
        self.assertIsNone(axmledit.root_attr(edited, "requiredSplitTypes"))
        self.assertEqual(axmledit.root_attr(edited, "package"), "com.example.game")
        self.assertEqual(axmledit.root_attr(edited, "versionCode"), "7")
        self.assertEqual(len(edited), len(data) - axmledit.ATTR_SIZE)

    # A base APK and two splits become one APK with the base manifest minus the split requirement and the entries of all three.
    def test_merge_splits(self):
        base_manifest = make_axml([("package", "com.example.game"), ("requiredSplitTypes", "base__abi")])
        split_manifest = make_axml([("package", "com.example.game"), ("split", "config.arm64_v8a")])
        with tempfile.TemporaryDirectory() as tmp:
            base = write_file(tmp, "base.apk", make_zip({"AndroidManifest.xml": base_manifest, "classes.dex": b"dex"}))
            lib = write_file(tmp, "lib.apk", make_zip({"AndroidManifest.xml": split_manifest, "lib/arm64-v8a/libgame.so": b"native" * 100}, stored=("lib/arm64-v8a/libgame.so",)))
            assets = write_file(tmp, "assets.apk", make_zip({"AndroidManifest.xml": split_manifest, "assets/a.ab": b"bundle"}))
            self.assertEqual(apkbuild.split_group([base, lib, assets]), (0, [1, 2]))
            merged = os.path.join(tmp, "merged.apk")
            apkbuild.merge_splits([base, lib, assets], 0, [1, 2], merged)
            with zipfile.ZipFile(merged) as z:
                self.assertEqual(sorted(z.namelist()), ["AndroidManifest.xml", "assets/a.ab", "classes.dex", "lib/arm64-v8a/libgame.so"])
                self.assertIsNone(axmledit.root_attr(z.read("AndroidManifest.xml"), "requiredSplitTypes"))
                info = z.getinfo("lib/arm64-v8a/libgame.so")
            with open(merged, "rb") as fh:
                fh.seek(info.header_offset + 26)
                name_length, extra_length = struct.unpack("<HH", fh.read(4))
            self.assertEqual((info.header_offset + 30 + name_length + extra_length) % 4096, 0)

    # An entry present in two parts is an error, not an overwrite.
    def test_merge_refuses_duplicate_entries(self):
        manifest = make_axml([("package", "com.example.game")])
        split = make_axml([("package", "com.example.game"), ("split", "config.x")])
        with tempfile.TemporaryDirectory() as tmp:
            base = write_file(tmp, "base.apk", make_zip({"AndroidManifest.xml": manifest, "a.txt": b"1"}))
            other = write_file(tmp, "other.apk", make_zip({"AndroidManifest.xml": split, "a.txt": b"2"}))
            with self.assertRaises(ValueError):
                apkbuild.merge_splits([base, other], 0, [1], os.path.join(tmp, "m.apk"))


# Tests the APK recipe: a patched APK is rebuilt from the original and the recipe.
class ZipRecipeTests(unittest.TestCase):
    # Same, changed-same-length, changed-longer and new entries all come back byte for byte, and the old signature files are dropped.
    def test_recipe_rebuilds_the_target(self):
        base_entries = {"keep.bin": b"unchanged" * 50, "patch.so": b"A" * 5000, "grow.txt": LONG_TEXT, "META-INF/CERT.RSA": b"old signature"}
        target_entries = {"keep.bin": base_entries["keep.bin"], "patch.so": b"A" * 2000 + b"B" * 16 + b"A" * 2984, "grow.txt": LONG_TEXT + b" more", "new.txt": b"made by us"}
        blobs = []
        with tempfile.TemporaryDirectory() as tmp:
            base = write_file(tmp, "base.apk", make_zip(base_entries))
            target = write_file(tmp, "target.apk", make_zip(target_entries))
            recipe = ziprecipe.make(base, target, lambda data: blobs.append(data) or len(blobs))
            kinds = {op[1]: (op[0], op[2] if op[0] == "delta" else None) for op in recipe["entries"]}
            self.assertEqual(kinds, {"keep.bin": ("same", None), "patch.so": ("delta", "p"), "grow.txt": ("delta", "c"), "new.txt": ("new", None)})
            built = os.path.join(tmp, "built.apk")
            ziprecipe.apply(base, recipe, lambda i: blobs[i - 1], built)
            with zipfile.ZipFile(built) as z:
                self.assertEqual({name: z.read(name) for name in z.namelist()}, target_entries)

    # A recipe applied to an APK that is not the original it was made for is refused.
    def test_wrong_original_is_refused(self):
        blobs = []
        with tempfile.TemporaryDirectory() as tmp:
            base = write_file(tmp, "base.apk", make_zip({"a.txt": LONG_TEXT}))
            target = write_file(tmp, "target.apk", make_zip({"a.txt": LONG_TEXT + b"!"}))
            recipe = ziprecipe.make(base, target, lambda data: blobs.append(data) or len(blobs))
            other = write_file(tmp, "other.apk", make_zip({"a.txt": b"something else entirely" * 30}))
            with self.assertRaises(chunkdelta.DeltaError):
                ziprecipe.apply(other, recipe, lambda i: blobs[i - 1], os.path.join(tmp, "out.apk"))


# Tests signing: a signed APK verifies, and a changed one does not.
@unittest.skipUnless(HAS_CRYPTO, NO_CRYPTO)
class ApkSignTests(unittest.TestCase):
    # A signed APK verifies with the key's certificate fingerprint; one changed afterwards is refused.
    def test_sign_and_verify(self):
        with tempfile.TemporaryDirectory() as tmp:
            unsigned = write_file(tmp, "a.apk", make_zip({"a.txt": LONG_TEXT, "b.txt": b"second"}, stored=("b.txt",)))
            key, cert = apksign.load_or_create_key(os.path.join(tmp, "key.pem"))
            signed = os.path.join(tmp, "signed.apk")
            apksign.sign(unsigned, signed, key, cert)
            fingerprint = cert.fingerprint(hashes.SHA256()).hex()
            self.assertEqual(apksign.verify(signed), [fingerprint])
            with open(signed, "rb") as fh:
                data = bytearray(fh.read())
            data[data.index(b"second")] ^= 0xFF
            tampered = write_file(tmp, "tampered.apk", bytes(data))
            with self.assertRaises(ValueError):
                apksign.verify(tampered)

    # The key file is made once and then reused, because an update must be signed with the same key.
    def test_key_is_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "k", "key.pem")
            first = apksign.load_or_create_key(path)[1]
            second = apksign.load_or_create_key(path)[1]
            self.assertEqual(first.fingerprint(hashes.SHA256()), second.fingerprint(hashes.SHA256()))


# A made-up self-signed certificate as PEM bytes.
def make_certificate():
    key = rsa.generate_private_key(65537, 2048)
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "test.example")])
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1) \
        .not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30)).sign(key, hashes.SHA256())
    return cert.public_bytes(serialization.Encoding.PEM)


# Tests the server certificate that the iOS build writes for the device.
@unittest.skipUnless(HAS_CRYPTO, NO_CRYPTO)
class IosCertTests(unittest.TestCase):
    # The payload's own certificate is written as a DER .cer with the instructions next to it.
    def test_write_from_payload(self):
        pem = make_certificate()
        index = {"default_server": "203.0.113.5", "server_cert": 1}
        lines = []
        with tempfile.TemporaryDirectory() as tmp:
            path = ioscert.write(tmp, index, lambda blob_id: pem, None, None, lines.append)
            self.assertEqual(os.path.basename(path), ioscert.CER_NAME)
            with open(path, "rb") as fh:
                self.assertEqual(x509.load_der_x509_certificate(fh.read()).subject.rfc4514_string(), "CN=test.example")
            with open(os.path.join(tmp, ioscert.README_NAME), encoding="utf-8") as fh:
                self.assertIn("test.example", fh.read())
        self.assertIn("written", lines[0])

    # A bare host gets the iOS port; a full address keeps its own port, or 443.
    def test_host_port(self):
        self.assertEqual(ioscert.host_port("203.0.113.5"), ("203.0.113.5", ioscert.IOS_PORT))
        self.assertEqual(ioscert.host_port("https://example.org:9000/"), ("example.org", 9000))
        self.assertEqual(ioscert.host_port("https://example.org"), ("example.org", 443))

    # With no certificate to be found the step only warns and returns None, so the rest of the install is not stopped.
    def test_missing_certificate_only_warns(self):
        lines = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(ioscert.urlfix, "server_cert", side_effect=OSError("no route")):
            self.assertIsNone(ioscert.write(tmp, {}, None, "203.0.113.9", None, lines.append))
        self.assertTrue(lines[0].startswith("WARNING"))


# A made-up device file service: the AFC calls the copy uses, over dictionaries.
class FakeAfc:
    # Starts with only the Documents folder.
    def __init__(self):
        self.files = {}    # path -> bytes
        self.dirs = {"/Documents"}    # folders that exist
        self.hang_on_hash = False    # when set, asking for a file's hash never answers

    # The names directly inside `path`.
    async def listdir(self, path):
        prefix = path.rstrip("/") + "/"
        names = {p[len(prefix):].split("/")[0] for p in list(self.files) + list(self.dirs) if p.startswith(prefix)}
        return sorted(names) + [".", ".."]

    # The kind and size of `path`.
    async def stat(self, path):
        if path in self.dirs:
            return {"st_ifmt": "S_IFDIR", "st_size": 0}
        return {"st_ifmt": "S_IFREG", "st_size": len(self.files[path])}

    # Creates `path` empty and returns it as its own handle.
    async def fopen(self, path, mode):
        self.files[path] = b""
        return path

    # Appends `chunk` to the file `handle`.
    async def fwrite(self, handle, chunk):
        self.files[handle] += chunk

    # Closes a file (nothing to do for dictionaries).
    async def fclose(self, handle):
        return None

    # The SHA-1 of `path`, as the device would work it out.
    async def get_file_hash(self, path):
        if self.hang_on_hash:
            await asyncio.sleep(60)
        return hashlib.sha1(self.files[path]).digest()

    # Creates the folder and its parents.
    async def makedirs(self, path):
        while path not in ("", "/"):
            self.dirs.add(path)
            path = path.rsplit("/", 1)[0]

    # Whether the folder exists.
    async def exists(self, path):
        return path in self.dirs

    # Closes the service.
    async def aclose(self):
        return None


# Connects a Device to a FakeAfc instead of a real USB device.
def fake_device(afc):
    # Stands in for Device._open: attaches the made-up service instead of looking for a USB device.
    async def open_fake(self, serial, pair_timeout):
        self.afc = afc
        self.name = "Test iPad"
        self.ios = "17.4"
    with mock.patch.object(devicecopy.Device, "_open", open_fake):
        return devicecopy.Device()


# Tests the copy of the output folder to an iPad.
class DeviceCopyTests(unittest.TestCase):
    # Makes an output-like folder with an Asset Files folder, which should be copied, and an ipa folder, which should not.
    def make_output(self, tmp):
        write_file(tmp, os.path.join("out", "Asset Files", "a.ab"), b"A" * 1000)
        write_file(tmp, os.path.join("out", "Asset Files", "b.ab"), b"B" * 2000)
        write_file(tmp, os.path.join("out", "ipa", "game.ipa"), b"not copied")
        return os.path.join(tmp, "out")

    # The first copy sends the files, a repeat skips them, and a changed file of the same size is sent again.
    def test_copy_skip_and_replace(self):
        afc = FakeAfc()
        device = fake_device(afc)
        self.addCleanup(device.close)
        with tempfile.TemporaryDirectory() as tmp:
            out = self.make_output(tmp)
            self.assertEqual(device.push(out)[:3], (2, 0, 3000))
            self.assertEqual(sorted(afc.files), ["/Documents/out/Asset Files/a.ab", "/Documents/out/Asset Files/b.ab"])
            self.assertEqual(device.push(out)[:3], (0, 2, 0))
            write_file(tmp, os.path.join("out", "Asset Files", "a.ab"), b"Z" * 1000)
            self.assertEqual(device.push(out)[:3], (1, 1, 1000))
            self.assertEqual(afc.files["/Documents/out/Asset Files/a.ab"], b"Z" * 1000)

    # A device that stops answering raises DeviceLost and marks the connection dead, instead of waiting for ever.
    def test_silent_device_is_lost(self):
        afc = FakeAfc()
        device = fake_device(afc)
        self.addCleanup(device.close)
        with tempfile.TemporaryDirectory() as tmp:
            out = self.make_output(tmp)
            device.push(out)
            afc.hang_on_hash = True
            with mock.patch.object(devicecopy, "HASH_TIMEOUT", 0.3), self.assertRaises(devicecopy.DeviceLost):
                device.push(out)
        self.assertTrue(device.dead)
        with self.assertRaises(devicecopy.DeviceLost):
            device.listdir()

    # Cancel stops the copy between files.
    def test_cancel(self):
        device = fake_device(FakeAfc())
        self.addCleanup(device.close)
        with tempfile.TemporaryDirectory() as tmp:
            out = self.make_output(tmp)
            with self.assertRaises(devicecopy.Cancelled):
                device.push(out, cancel=lambda: True)


# Tests the window-free choices of the installer.
class ChoicesTests(unittest.TestCase):
    # The rows the player left empty are named, and the inputs the engine gets skip them.
    def test_missing_slots_and_inputs(self):
        values = {"cn_apk": "C:/x/cn.apk", "cn_files": ""}
        self.assertEqual(choices.missing_slots("cn", values), ["CN game files"])
        inputs, apks, metadata = choices.engine_inputs("cn", values, tempfile.gettempdir())
        self.assertEqual(inputs, [("cn_apk", "C:/x/cn.apk", choices.APK_PREFIX)])
        self.assertEqual((apks, metadata), (["C:/x/cn.apk"], "C:/x/cn.apk"))

    # An update needs less space than a full install, because copies of files already in the player's folder are not written.
    def test_update_needs_less_than_full(self):
        index = {"install_pools": ["cn_files"], "rows": {"a": {"k": "copy", "pool": "cn_files", "size": 100}, "b": {"k": "ship", "size": 7}}}
        self.assertEqual(choices.needed_bytes(index, "full"), 107)
        self.assertEqual(choices.needed_bytes(index, "update"), 7)


# Tests a whole small install: a copy row, a shipped row, a refused run and an update.
class InstallTests(unittest.TestCase):
    # Makes a payload with one copied file (found by content in the player's folder) and one shipped file, and returns its path and the folder.
    def make_payload(self, tmp):
        original = b"original game file " * 20
        write_file(tmp, os.path.join("game", "sub", "original.ab"), original)
        writer = payload.Writer(os.path.join(tmp, "p.bbp"))
        rows = {
            "copied.ab": {"k": "copy", "md5": hashlib.md5(original).hexdigest().upper(), "size": len(original), "pool": "game"},
            "shipped.ab": {"k": "ship", "md5": hashlib.md5(b"ours").hexdigest().upper(), "size": 4, "b": writer.blob(b"ours")},
        }
        writer.close({"target": "cn", "install_pools": ["game"], "rows": rows})
        return os.path.join(tmp, "p.bbp"), os.path.join(tmp, "game")

    # A full install writes both files and a manifest of them; an update writes only the shipped one.
    @unittest.skipUnless(HAS_UNITYPY, NO_UNITYPY)
    def test_full_and_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, game = self.make_payload(tmp)
            full = os.path.join(tmp, "full")
            self.assertEqual(install.run(path, [("game", game, None)], full, "full", progress=lambda text: None), install.EXIT_OK)
            self.assertEqual(sorted(os.listdir(full)), ["copied.ab", "installer_manifest.json", "shipped.ab"])
            with open(os.path.join(full, "installer_manifest.json")) as fh:
                self.assertEqual(sorted(json.load(fh)["files"]), ["copied.ab", "shipped.ab"])
            update = os.path.join(tmp, "update")
            self.assertEqual(install.run(path, [("game", game, None)], update, "update", progress=lambda text: None), install.EXIT_OK)
            self.assertEqual(sorted(os.listdir(update)), ["installer_manifest.json", "shipped.ab"])

    # A wrong input is reported before anything is written, with exit code 2.
    def test_wrong_input_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path, _game = self.make_payload(tmp)
            elsewhere = os.path.join(tmp, "elsewhere")
            write_file(tmp, os.path.join("elsewhere", "x.ab"), b"some other file")
            lines = []
            out = os.path.join(tmp, "out")
            self.assertEqual(install.run(path, [("game", elsewhere, None)], out, "full", progress=lines.append), install.EXIT_REFUSED)
            self.assertFalse(os.path.exists(out))
            self.assertTrue(any("INPUTS DO NOT MATCH" in line for line in lines))

    # A payload that needs a newer installer is refused with a clear message.
    def test_payload_needing_a_newer_installer(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer = payload.Writer(os.path.join(tmp, "p.bbp"))
            writer.close({"target": "cn", "rows": {}, "min_installer": install.ENGINE_VERSION + 1})
            lines = []
            self.assertEqual(install.run(os.path.join(tmp, "p.bbp"), [], os.path.join(tmp, "out"), "full", progress=lines.append), install.EXIT_REFUSED)
            self.assertIn("TOO OLD", lines[0])


if __name__ == "__main__":
    unittest.main()
