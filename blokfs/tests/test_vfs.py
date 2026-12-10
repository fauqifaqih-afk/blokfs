import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from vfs_core import MAX_FILE, Shell, VFS, VFSError


class TestVFS(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.disk = os.path.join(self.tmp.name, "disk.vfs")
        self.v = VFS()
        self.v.format(self.disk, 2)

    def tearDown(self):
        self.v.close()
        self.tmp.cleanup()

    def test_format(self):
        self.assertEqual(os.path.getsize(self.disk), 2 * 1024 * 1024)
        self.assertEqual(self.v.info()["inode_terpakai"], 1)

    def test_mkdir_write_read_ls(self):
        self.v.mkdir("/a")
        self.v.write("/a/f", b"halo")
        self.v.write("/a/f", b" dunia", append=True)
        self.assertEqual(self.v.read("/a/f"), b"halo dunia")
        self.assertEqual([n for n, _ in self.v.listdir("/a")], ["f"])

    def test_indirect_block(self):
        data = os.urandom(300_000)
        self.v.write("/besar", data)
        self.assertEqual(self.v.read("/besar"), data)
        self.assertNotEqual(self.v.lookup("/besar").indirect, 0)

    def test_copy_move(self):
        self.v.mkdir("/a")
        self.v.write("/a/f", b"x")
        self.v.copy("/a", "/b")
        self.v.move("/a/f", "/b/g")
        self.assertEqual(self.v.read("/b/g"), b"x")
        self.assertEqual(self.v.read("/b/f"), b"x")
        self.assertFalse(self.v.exists("/a/f"))

    def test_errors(self):
        self.v.mkdir("/a")
        for action in (lambda: self.v.mkdir("/a"),
                       lambda: self.v.move("/a", "/a/b"),
                       lambda: self.v.copy("/a", "/a"),
                       lambda: self.v.remove("/"),
                       lambda: self.v.write("/f", bytes(MAX_FILE + 1))):
            self.assertRaises(VFSError, action)
        self.assertFalse(self.v.exists("/f"))

    def test_rm_frees_resources(self):
        before = self.v.info()
        self.v.mkdir("/a")
        self.v.write("/a/f", bytes(100_000))
        self.v.remove("/a")
        self.assertEqual(self.v.info(), before)

    def test_disk_full(self):
        count = 0
        with self.assertRaises(VFSError):
            while True:
                self.v.write(f"/f{count}", bytes(500_000))
                count += 1
        self.assertFalse(self.v.exists(f"/f{count}"))
        self.assertEqual(self.v.read("/f0"), bytes(500_000))

    def test_find(self):
        self.v.mkdir("/a")
        self.v.write("/a/Laporan.txt")
        self.assertEqual(self.v.find("lapor"), ["/a/Laporan.txt"])

    def test_persistence(self):
        self.v.write("/f", b"tetap ada")
        self.v.close()
        self.v.open(self.disk)
        self.assertEqual(self.v.read("/f"), b"tetap ada")

    def test_shell(self):
        sh = Shell(self.v, self.disk)
        for line in ("mkdir d", "cd d", "write f halo"):
            self.assertNotIn("error", sh.run(line))
        self.assertEqual(sh.run("cat /d/f"), "halo")
        self.assertIn("error", sh.run("rm /d"))
        self.assertIn("error", sh.run("mv"))


if __name__ == "__main__":
    unittest.main()
