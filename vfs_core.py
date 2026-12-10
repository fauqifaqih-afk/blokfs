"""Engine Virtual File System: semua data disimpan dalam satu berkas disk (disk.vfs).

Oleh: Muhamad Fauqi Alifaqih (251011401243)
"""
import os
import shlex
import struct
import time

MAGIC = b"FQFS"
BS = 2048                       # ukuran blok (byte)
NINODES = 256
SUPER = struct.Struct("<4s6I")  # magic, bs, total, ninodes, bitmap, itable, data
INODE = struct.Struct("<B3xII12II")   # type, size, mtime, direct[12], indirect
DIRENT = struct.Struct("<I60s")       # nomor inode, nama
NDIRECT = 12
PTRS = BS // 4
MAX_FILE = (NDIRECT + PTRS) * BS
MAX_NAME = 59
FREE, FILE, DIR = 0, 1, 2


class VFSError(Exception):
    pass


def blocks_for(size):
    """Jumlah blok data + blok indirect untuk menyimpan `size` byte."""
    n = (size + BS - 1) // BS
    return n + (1 if n > NDIRECT else 0)


class Inode:
    def __init__(self, no, kind=FREE, size=0, mtime=0, direct=None, indirect=0):
        self.no, self.type, self.size, self.mtime = no, kind, size, mtime
        self.direct = direct or [0] * NDIRECT
        self.indirect = indirect

    def pack(self):
        return INODE.pack(self.type, self.size, self.mtime, *self.direct, self.indirect)


class VFS:
    def __init__(self):
        self.f = None
        self.path = None

    # ------------------------------------------------------------- disk
    def format(self, path, size_mb=8):
        if not 1 <= size_mb <= 64:
            raise VFSError("Ukuran disk harus 1 sampai 64 MB")
        self.close()
        self.total = size_mb * 1024 * 1024 // BS
        self.ninodes = NINODES
        self.bitmap_start = 1
        self.itable_start = 1 + (self.total + BS * 8 - 1) // (BS * 8)
        self.data_start = self.itable_start + (NINODES * INODE.size + BS - 1) // BS
        self.f = open(path, "w+b")
        self.path = path
        self.f.truncate(self.total * BS)
        self._write_at(0, SUPER.pack(MAGIC, BS, self.total, NINODES, self.bitmap_start,
                                     self.itable_start, self.data_start))
        self.bitmap = bytearray((self.total + 7) // 8)
        for b in range(self.data_start):
            self._mark(b, True)
        self._save_bitmap()
        self._save(Inode(0, DIR, 0, int(time.time())))
        self.f.flush()

    def open(self, path):
        f = open(path, "r+b")
        head = f.read(SUPER.size)
        if len(head) != SUPER.size or head[:4] != MAGIC:
            f.close()
            raise VFSError("Berkas ini bukan disk VFS")
        _, bs, total, ninodes, bm, it, data = SUPER.unpack(head)
        if bs != BS or os.path.getsize(path) != total * BS:
            f.close()
            raise VFSError("Disk rusak atau tidak didukung")
        self.close()
        self.f, self.path = f, path
        self.total, self.ninodes = total, ninodes
        self.bitmap_start, self.itable_start, self.data_start = bm, it, data
        f.seek(bm * BS)
        self.bitmap = bytearray(f.read((total + 7) // 8))

    def close(self):
        if self.f:
            self.f.close()
        self.f = self.path = None

    def _check(self):
        if not self.f:
            raise VFSError("Belum ada disk. Jalankan format atau buka disk")

    def _write_at(self, pos, data):
        self.f.seek(pos)
        self.f.write(data)

    def _read_block(self, b):
        self.f.seek(b * BS)
        return self.f.read(BS)

    # ------------------------------------------------------------- bitmap
    def used(self, b):
        return bool(self.bitmap[b // 8] & (1 << (b % 8)))

    def _mark(self, b, on):
        if on:
            self.bitmap[b // 8] |= 1 << (b % 8)
        else:
            self.bitmap[b // 8] &= ~(1 << (b % 8)) & 0xFF

    def _save_bitmap(self):
        self._write_at(self.bitmap_start * BS, bytes(self.bitmap))

    def free_blocks(self):
        return sum(not self.used(b) for b in range(self.data_start, self.total))

    # ------------------------------------------------------------- inode
    def _load(self, no):
        self.f.seek(self.itable_start * BS + no * INODE.size)
        v = INODE.unpack(self.f.read(INODE.size))
        return Inode(no, v[0], v[1], v[2], list(v[3:15]), v[15])

    def _save(self, node):
        self._write_at(self.itable_start * BS + node.no * INODE.size, node.pack())

    def used_inodes(self):
        return sum(self._load(i).type != FREE for i in range(self.ninodes))

    def _new_inode(self, kind):
        for i in range(self.ninodes):
            if self._load(i).type == FREE:
                node = Inode(i, kind, 0, int(time.time()))
                self._save(node)
                return node
        raise VFSError("Inode habis")

    def blocks_of(self, node):
        n = (node.size + BS - 1) // BS
        out = node.direct[:min(n, NDIRECT)]
        if n > NDIRECT:
            ptrs = struct.unpack(f"<{PTRS}I", self._read_block(node.indirect))
            out += ptrs[:n - NDIRECT]
        return out

    # ------------------------------------------------------------- isi inode
    def _data(self, node):
        return b"".join(self._read_block(b) for b in self.blocks_of(node))[:node.size]

    def _release(self, node):
        for b in self.blocks_of(node):
            self._mark(b, False)
        if node.indirect:
            self._mark(node.indirect, False)
        node.direct, node.indirect, node.size = [0] * NDIRECT, 0, 0

    def _store(self, node, data):
        """Ganti isi inode. Ruang dicek dulu agar tidak setengah menulis."""
        if len(data) > MAX_FILE:
            raise VFSError(f"File terlalu besar (maksimum {MAX_FILE} byte)")
        if blocks_for(len(data)) > self.free_blocks() + blocks_for(node.size):
            raise VFSError("Ruang disk tidak cukup")
        self._release(node)
        free = (b for b in range(self.data_start, self.total) if not self.used(b))
        blocks = []
        for i in range(0, len(data), BS):
            b = next(free)
            self._mark(b, True)
            self._write_at(b * BS, data[i:i + BS].ljust(BS, b"\0"))
            blocks.append(b)
        node.direct = (blocks[:NDIRECT] + [0] * NDIRECT)[:NDIRECT]
        if len(blocks) > NDIRECT:
            node.indirect = next(free)
            self._mark(node.indirect, True)
            rest = blocks[NDIRECT:]
            self._write_at(node.indirect * BS,
                           struct.pack(f"<{PTRS}I", *rest, *[0] * (PTRS - len(rest))))
        node.size, node.mtime = len(data), int(time.time())
        self._save(node)
        self._save_bitmap()
        self.f.flush()

    # ------------------------------------------------------------- direktori
    def _entries(self, node):
        return {name.rstrip(b"\0").decode(): no
                for no, name in DIRENT.iter_unpack(self._data(node))}

    def _set_entries(self, node, entries):
        self._store(node, b"".join(DIRENT.pack(no, name.encode())
                                   for name, no in entries.items()))

    def _walk(self, path):
        """Kembalikan rantai [(nama, inode)] dari root sampai target."""
        self._check()
        chain = [("", self._load(0))]
        for part in path.split("/"):
            node = chain[-1][1]
            if part == "":
                continue
            if node.type != DIR:
                raise VFSError(f"{path}: bukan folder")
            if part == ".":
                continue
            if part == "..":
                if len(chain) > 1:
                    chain.pop()
                continue
            entries = self._entries(node)
            if part not in entries:
                raise VFSError(f"{path}: tidak ditemukan")
            chain.append((part, self._load(entries[part])))
        return chain

    def lookup(self, path):
        return self._walk(path)[-1][1]

    def exists(self, path):
        try:
            self.lookup(path)
            return True
        except VFSError:
            return False

    def abspath(self, path):
        return "/" + "/".join(n for n, _ in self._walk(path)[1:])

    def _parent(self, path):
        head, sep, name = path.rstrip("/").rpartition("/")
        if sep and not head:
            head = "/"
        self._check_name(name)
        chain = self._walk(head or ".")
        if chain[-1][1].type != DIR:
            raise VFSError(f"{head}: bukan folder")
        return chain, name

    @staticmethod
    def _check_name(name):
        if name in ("", ".", "..") or "/" in name or "\0" in name:
            raise VFSError("Nama tidak valid")
        if len(name.encode()) > MAX_NAME:
            raise VFSError(f"Nama maksimal {MAX_NAME} byte")

    def _create(self, path, kind):
        chain, name = self._parent(path)
        parent = chain[-1][1]
        entries = self._entries(parent)
        if name in entries:
            raise VFSError(f"{path}: sudah ada")
        node = self._new_inode(kind)
        entries[name] = node.no
        try:
            self._set_entries(parent, entries)
        except VFSError:
            self._save(Inode(node.no))      # batalkan inode
            raise
        return node

    # ------------------------------------------------------------- operasi
    def mkdir(self, path):
        self._create(path, DIR)
        self.f.flush()

    def write(self, path, data=b"", append=False):
        created = not self.exists(path)
        node = self._create(path, FILE) if created else self.lookup(path)
        if node.type != FILE:
            raise VFSError(f"{path}: adalah folder")
        try:
            self._store(node, (self._data(node) if append else b"") + data)
        except VFSError:
            if created:
                self.remove(path)
            raise

    def read(self, path):
        node = self.lookup(path)
        if node.type != FILE:
            raise VFSError(f"{path}: bukan file")
        return self._data(node)

    def listdir(self, path="/"):
        node = self.lookup(path)
        if node.type != DIR:
            raise VFSError(f"{path}: bukan folder")
        items = [(name, self._load(no)) for name, no in self._entries(node).items()]
        return sorted(items, key=lambda x: (x[1].type != DIR, x[0].lower()))

    def _destroy(self, node):
        if node.type == DIR:
            for no in self._entries(node).values():
                self._destroy(self._load(no))
        self._release(node)
        self._save(Inode(node.no))

    def remove(self, path):
        chain = self._walk(path)
        if len(chain) == 1:
            raise VFSError("Folder root tidak boleh dihapus")
        (name, node), parent = chain[-1], chain[-2][1]
        entries = self._entries(parent)
        del entries[name]
        self._set_entries(parent, entries)
        self._destroy(node)
        self._save_bitmap()
        self.f.flush()

    def _target(self, src, dst):
        """Aturan cp/mv: jika tujuan folder, masukkan ke dalamnya."""
        chain = self._walk(src)
        if len(chain) == 1:
            raise VFSError("Folder root tidak bisa disalin atau dipindah")
        if self.exists(dst) and self.lookup(dst).type == DIR:
            dst = dst.rstrip("/") + "/" + chain[-1][0]
        parent_chain, name = self._parent(dst)
        if any(n.no == chain[-1][1].no for _, n in parent_chain):
            raise VFSError("Tidak bisa menyalin/memindah folder ke dalam dirinya")
        if name in self._entries(parent_chain[-1][1]):
            raise VFSError(f"{dst}: sudah ada")
        return chain, parent_chain, name, dst

    def copy(self, src, dst):
        chain, _, _, dst = self._target(src, dst)
        node = chain[-1][1]
        if node.type == FILE:
            self.write(dst, self._data(node))
            return
        self.mkdir(dst)
        try:
            for name, _ in self.listdir(src):
                self.copy(f"{src.rstrip('/')}/{name}", f"{dst}/{name}")
        except VFSError:
            self.remove(dst)                # buang salinan setengah jadi
            raise

    def move(self, src, dst):
        chain, parent_chain, name, _ = self._target(src, dst)
        (old, node), old_parent = chain[-1], chain[-2][1]
        new_parent = parent_chain[-1][1]
        if new_parent.no == old_parent.no:
            entries = self._entries(old_parent)
            del entries[old]
            entries[name] = node.no
            self._set_entries(old_parent, entries)
            return
        entries = self._entries(new_parent)
        entries[name] = node.no
        self._set_entries(new_parent, entries)
        old_parent = self._load(old_parent.no)
        entries = self._entries(old_parent)
        del entries[old]
        self._set_entries(old_parent, entries)

    def find(self, keyword, path="/"):
        """Cari nama yang mengandung kata kunci, sampai ke subfolder."""
        found = []
        for name, node in self.listdir(path):
            full = f"{path.rstrip('/')}/{name}"
            if keyword.lower() in name.lower():
                found.append(full)
            if node.type == DIR:
                found += self.find(keyword, full)
        return found

    def stat(self, path):
        node = self.lookup(path)
        return {"inode": node.no, "tipe": "folder" if node.type == DIR else "file",
                "ukuran": node.size, "diubah": time.strftime("%Y-%m-%d %H:%M",
                                                             time.localtime(node.mtime)),
                "blok": self.blocks_of(node)}

    def info(self):
        self._check()
        return {"ukuran_blok": BS, "total_blok": self.total, "blok_bebas": self.free_blocks(),
                "inode_terpakai": self.used_inodes(), "total_inode": self.ninodes}


HELP = """format [MB] | open
mkdir <path> | create <path> | write <path> <teks> | append <path> <teks>
cat <path> | ls [path] | cd <path> | rm <path>
cp <asal> <tujuan> | mv <asal> <tujuan> | stat <path> | find <kata> | info | help"""


class Shell:
    """Penerjemah perintah teks, dipakai konsol GUI."""

    def __init__(self, vfs, disk="disk.vfs"):
        self.vfs, self.disk, self.cwd = vfs, disk, "/"

    def full(self, path):
        return path if path.startswith("/") else f"{self.cwd.rstrip('/')}/{path}"

    def run(self, line):
        try:
            return self._run(shlex.split(line))
        except (VFSError, OSError) as e:
            return f"error: {e}"
        except (IndexError, ValueError):
            return "error: argumen salah (ketik help)"

    def _run(self, args):
        if not args:
            return ""
        cmd, a, v = args[0].lower(), args[1:], self.vfs
        if cmd == "help":
            return HELP
        if cmd == "format":
            v.format(self.disk, int(a[0]) if a else 8)
            self.cwd = "/"
            return "Disk berhasil diformat"
        if cmd == "open":
            v.open(self.disk)
            self.cwd = "/"
            return "Disk dibuka"
        if cmd == "info":
            return "\n".join(f"{k}: {x}" for k, x in v.info().items())
        if cmd in ("ls", "dir"):
            items = v.listdir(self.full(a[0]) if a else self.cwd)
            return "\n".join(f"{'<DIR>' if n.type == DIR else n.size:>8}  {name}"
                             for name, n in items) or "(kosong)"
        if cmd == "cd":
            path = v.abspath(self.full(a[0]))
            if v.lookup(path).type != DIR:
                raise VFSError("bukan folder")
            self.cwd = path
            return ""
        if cmd == "mkdir":
            v.mkdir(self.full(a[0]))
        elif cmd == "create":
            path = self.full(a[0])
            if v.exists(path):
                raise VFSError(f"{path}: sudah ada")
            v.write(path)
        elif cmd in ("write", "append"):
            v.write(self.full(a[0]), " ".join(a[1:]).encode(), append=cmd == "append")
        elif cmd in ("cat", "read"):
            return v.read(self.full(a[0])).decode(errors="replace")
        elif cmd in ("rm", "delete"):
            path = v.abspath(self.full(a[0]))
            if self.cwd == path or self.cwd.startswith(path + "/"):
                raise VFSError("folder sedang dibuka")
            v.remove(path)
        elif cmd in ("cp", "copy"):
            v.copy(self.full(a[0]), self.full(a[1]))
        elif cmd in ("mv", "move"):
            src = v.abspath(self.full(a[0]))
            if self.cwd == src or self.cwd.startswith(src + "/"):
                raise VFSError("folder sedang dibuka")
            v.move(src, self.full(a[1]))
        elif cmd == "find":
            return "\n".join(v.find(a[0])) or "tidak ditemukan"
        elif cmd == "stat":
            return "\n".join(f"{k}: {x}" for k, x in v.stat(self.full(a[0])).items())
        else:
            return f"perintah tidak dikenal: {cmd}"
        return "OK"
