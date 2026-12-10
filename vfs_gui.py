"""Antarmuka Tkinter untuk Virtual File System.

Oleh: Muhamad Fauqi Alifaqih (251011401243)
"""
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from vfs_core import DIR, MAX_FILE, Shell, VFS, VFSError


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("BlokFS - Muhamad Fauqi Alifaqih")
        self.geometry("1100x700")
        self.vfs = VFS()
        self.shell = Shell(self.vfs)
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Treeview", rowheight=26)
        style.map("Treeview", background=[("selected", "#ea580c")])

        # sidebar tombol di kiri
        side = tk.Frame(self, bg="#292524", padx=10, pady=10)
        side.pack(side="left", fill="y")
        tk.Label(side, text="BlokFS", bg="#292524", fg="#fb923c",
                 font=("Segoe UI", 20, "bold")).pack(pady=(0, 10))
        groups = (("DISK", (("Format", self.format_disk), ("Buka", self.open_disk),
                            ("Info", self.show_info))),
                  ("BUAT", (("Folder", self.new_folder), ("File", self.new_file))),
                  ("OLAH", (("Edit", self.edit), ("Salin", lambda: self.transfer("cp")),
                            ("Pindah", lambda: self.transfer("mv")), ("Hapus", self.delete))),
                  ("KOMPUTER", (("Import", self.import_file), ("Export", self.export_file))))
        for title, buttons in groups:
            tk.Label(side, text=title, bg="#292524", fg="#a8a29e",
                     font=("Segoe UI", 8, "bold"), anchor="w").pack(fill="x", pady=(8, 2))
            for text, cmd in buttons:
                tk.Button(side, text=text, command=cmd, width=12, relief="flat",
                          bg="#44403c", fg="white", activebackground="#ea580c",
                          activeforeground="white").pack(pady=1)

        main = ttk.Frame(self, padding=8)
        main.pack(side="left", fill="both", expand=True)

        # peta blok di atas
        ttk.Label(main, text="Peta blok:  hitam = metadata, cokelat = terpakai, "
                             "oranye = milik item terpilih").pack(anchor="w")
        self.map = tk.Canvas(main, height=96, bg="white", highlightthickness=0)
        self.map.pack(fill="x", pady=(4, 8))
        self.map.bind("<Configure>", lambda e: self.draw_map())

        nav = ttk.Frame(main)
        nav.pack(fill="x")
        ttk.Button(nav, text="Naik", command=self.go_up).pack(side="left")
        self.status = tk.StringVar(value="Belum ada disk. Klik Format atau Buka.")
        ttk.Label(nav, textvariable=self.status, padding=(8, 0)).pack(side="left")

        # daftar file, lalu tab pohon folder & konsol di kanan
        mid = ttk.PanedWindow(main, orient="horizontal")
        mid.pack(fill="both", expand=True, pady=(6, 0))
        self.table = ttk.Treeview(mid, columns=("tipe", "ukuran", "inode"))
        self.table.heading("#0", text="Nama")
        self.table.column("#0", width=200)
        for col in ("tipe", "ukuran", "inode"):
            self.table.heading(col, text=col.title())
            self.table.column(col, width=75, anchor="center")
        mid.add(self.table, weight=3)
        tabs = ttk.Notebook(mid)
        mid.add(tabs, weight=2)
        term = ttk.Frame(tabs)
        self.tree = ttk.Treeview(tabs, show="tree")
        tabs.add(term, text="Terminal")
        tabs.add(self.tree, text="Pohon Folder")
        self.entry = ttk.Entry(term, font=("Consolas", 10))
        self.entry.pack(side="bottom", fill="x")
        self.out = tk.Text(term, width=40, bg="#1c1917", fg="#fed7aa", font=("Consolas", 10))
        self.out.pack(fill="both", expand=True)

        self.entry.bind("<Return>", self.on_command)
        self.tree.bind("<<TreeviewSelect>>", self.on_tree)
        self.table.bind("<<TreeviewSelect>>", lambda e: self.draw_map())
        self.table.bind("<Double-1>", lambda e: self.open_item())
        self.table.bind("<Delete>", lambda e: self.delete())
        self.log("Ketik 'help' untuk daftar perintah.")

    # ------------------------------------------------------------- bantu
    def log(self, text):
        self.out.insert("end", text + "\n")
        self.out.see("end")

    def guard(self, action):
        try:
            action()
        except (VFSError, OSError) as e:
            messagebox.showerror("Kesalahan", str(e))
        self.refresh()

    def selected(self):
        sel = self.table.selection()
        if not sel:
            messagebox.showinfo("Pilih dulu", "Pilih file atau folder di daftar.")
            return None
        return self.shell.full(self.table.item(sel[0], "text"))

    def ask(self, title, label):
        return simpledialog.askstring(title, label, parent=self)

    # ------------------------------------------------------------- tampilan
    def refresh(self):
        self.tree.delete(*self.tree.get_children())
        self.table.delete(*self.table.get_children())
        if not self.vfs.f:
            return
        if not self.vfs.exists(self.shell.cwd):
            self.shell.cwd = "/"
        self.tree.insert("", "end", iid="/", text="/ (root)", open=True)
        self.fill_tree("/")
        for name, node in self.vfs.listdir(self.shell.cwd):
            kind = "Folder" if node.type == DIR else "File"
            size = "-" if node.type == DIR else node.size
            self.table.insert("", "end", text=name, values=(kind, size, node.no))
        i = self.vfs.info()
        self.status.set(f"Lokasi: {self.shell.cwd}   |   Blok bebas: {i['blok_bebas']}"
                        f" x {i['ukuran_blok']} B   |   Inode: {i['inode_terpakai']}"
                        f"/{i['total_inode']}")
        self.draw_map()

    def fill_tree(self, path):
        for name, node in self.vfs.listdir(path):
            if node.type == DIR:
                child = f"{path.rstrip('/')}/{name}"
                self.tree.insert(path, "end", iid=child, text=name, open=True)
                self.fill_tree(child)

    def selected_blocks(self):
        sel = self.table.selection()
        if not sel:
            return set()
        path = self.shell.full(self.table.item(sel[0], "text"))
        if not self.vfs.exists(path):
            return set()
        node = self.vfs.lookup(path)
        return set(self.vfs.blocks_of(node)) | ({node.indirect} - {0})

    def draw_map(self):
        self.map.delete("all")
        if not self.vfs.f:
            return
        cell = 6
        cols = max(self.map.winfo_width(), 100) // cell
        rows = 96 // cell
        per = max(1, -(-self.vfs.total // (cols * rows)))   # blok per kotak
        mine = self.selected_blocks()
        for k in range(-(-self.vfs.total // per)):
            group = range(k * per, min((k + 1) * per, self.vfs.total))
            if group.start < self.vfs.data_start:
                color = "#1c1917"
            elif mine.intersection(group):
                color = "#f97316"
            elif any(self.vfs.used(b) for b in group):
                color = "#92400e"
            else:
                color = "#e7e5e4"
            x, y = k % cols * cell, k // cols * cell
            self.map.create_rectangle(x, y, x + 5, y + 5, fill=color, width=0)

    def on_tree(self, _):
        sel = self.tree.selection()
        if sel and sel[0] != self.shell.cwd:
            self.shell.cwd = sel[0]
            self.refresh()

    def on_command(self, _):
        line = self.entry.get()
        self.entry.delete(0, "end")
        self.log(f"vfs:{self.shell.cwd}> {line}")
        self.log(self.shell.run(line))
        self.refresh()

    # ------------------------------------------------------------- aksi
    def format_disk(self):
        path = filedialog.asksaveasfilename(initialfile="disk.vfs", defaultextension=".vfs")
        if not path:
            return
        size = simpledialog.askinteger("Format", "Ukuran disk (MB):", initialvalue=8,
                                       minvalue=1, maxvalue=64, parent=self)
        if size:
            self.shell.disk, self.shell.cwd = path, "/"
            self.guard(lambda: self.vfs.format(path, size))

    def open_disk(self):
        path = filedialog.askopenfilename(filetypes=[("Disk VFS", "*.vfs")])
        if path:
            self.shell.disk, self.shell.cwd = path, "/"
            self.guard(lambda: self.vfs.open(path))

    def new_folder(self):
        name = self.ask("Folder Baru", "Nama folder:")
        if name:
            self.guard(lambda: self.vfs.mkdir(self.shell.full(name)))

    def new_file(self):
        name = self.ask("File Baru", "Nama file:")
        if not name:
            return
        path = self.shell.full(name)
        if self.vfs.f and self.vfs.exists(path):
            messagebox.showerror("Kesalahan", "Nama sudah ada")
            return
        self.guard(lambda: self.vfs.write(path))
        if self.vfs.f and self.vfs.exists(path):
            self.editor(path)

    def editor(self, path):
        try:
            text = self.vfs.read(path).decode("utf-8")
        except UnicodeDecodeError:
            messagebox.showinfo("File biner", "Gunakan Export untuk file biner.")
            return
        except VFSError as e:
            messagebox.showerror("Kesalahan", str(e))
            return
        win = tk.Toplevel(self)
        win.title(path)
        box = tk.Text(win, width=70, height=20)
        box.insert("1.0", text)
        box.pack(fill="both", expand=True)

        def save(_=None):
            self.guard(lambda: self.vfs.write(path, box.get("1.0", "end-1c").encode()))

        ttk.Button(win, text="Simpan (Ctrl+S)", command=save).pack(pady=4)
        win.bind("<Control-s>", save)
        win.transient(self)
        win.grab_set()          # cegah file dipindah/dihapus saat diedit

    def open_item(self):
        path = self.selected()
        if not path:
            return
        if self.vfs.lookup(path).type == DIR:
            self.shell.cwd = self.vfs.abspath(path)
            self.refresh()
        else:
            self.editor(path)

    def edit(self):
        self.open_item()

    def delete(self):
        path = self.selected()
        if path and messagebox.askyesno("Hapus", f"Hapus {path} beserta isinya?"):
            self.guard(lambda: self.vfs.remove(path))

    def transfer(self, kind):
        src = self.selected()
        if not src:
            return
        dst = self.ask("Salin" if kind == "cp" else "Pindah", "Path tujuan:")
        if dst:
            action = self.vfs.copy if kind == "cp" else self.vfs.move
            self.guard(lambda: action(src, self.shell.full(dst)))

    def show_info(self):
        if not self.vfs.f:
            return
        sel = self.table.selection()
        data = self.vfs.stat(self.selected()) if sel else self.vfs.info()
        messagebox.showinfo("Info", "\n".join(f"{k}: {v}" for k, v in data.items()))

    def import_file(self):
        src = filedialog.askopenfilename()
        if not src:
            return

        def action():
            with open(src, "rb") as f:
                data = f.read(MAX_FILE + 1)
            path = self.shell.full(src.replace("\\", "/").rsplit("/", 1)[-1])
            if self.vfs.exists(path):
                raise VFSError("Nama sudah ada")
            self.vfs.write(path, data)

        self.guard(action)

    def export_file(self):
        path = self.selected()
        if not path:
            return
        dst = filedialog.asksaveasfilename(initialfile=path.rsplit("/", 1)[-1])
        if dst:
            def action():
                data = self.vfs.read(path)
                with open(dst, "wb") as f:
                    f.write(data)
            self.guard(action)

    def go_up(self):
        if self.vfs.f:
            self.shell.cwd = self.vfs.abspath(self.shell.full(".."))
            self.refresh()


if __name__ == "__main__":
    App().mainloop()
