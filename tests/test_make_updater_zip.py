# Tests the zip of the updater's program files that the PC launcher downloads.
import hashlib
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer", "devtools"))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "installer"))
import make_updater_zip
import pcbuild


class MakeUpdaterZipTest(unittest.TestCase):
    # The zip holds exactly the files the installer copies into a new install, each with the same bytes as the source.
    def test_holds_the_installers_files(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            out = os.path.join(folder, "CE_Updater.zip")
            make_updater_zip.make(out)
            with zipfile.ZipFile(out) as archive:
                self.assertEqual(sorted(archive.namelist()), sorted(pcbuild.UPDATER_FILES))
                for name in pcbuild.UPDATER_FILES:
                    with open(os.path.join(make_updater_zip.SOURCE, name), "rb") as handle:
                        self.assertEqual(archive.read(name), handle.read())

    # Building twice gives the same bytes, so the checksum in a release manifest can be checked by building the zip again.
    def test_same_bytes_every_time(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            first, second = os.path.join(folder, "a.zip"), os.path.join(folder, "b.zip")
            make_updater_zip.make(first)
            make_updater_zip.make(second)
            with open(first, "rb") as one, open(second, "rb") as two:
                self.assertEqual(hashlib.sha256(one.read()).hexdigest(), hashlib.sha256(two.read()).hexdigest())


if __name__ == "__main__":
    unittest.main()
