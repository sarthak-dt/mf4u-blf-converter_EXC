"""DriveTech MF4U to BLF Converter (desktop app).

Pick a .mf4u file, click Convert, and get a Vector BLF file with all raw CAN frames.
The original file is never modified.
"""
import multiprocessing as mp
import os
import queue
import shutil
import sys
import tempfile
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import psutil


APP_NAME = "DriveTech MF4U to BLF Converter"


def resource_path(rel):
    """Path of a bundled file, both when run from source and from the .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, rel)


# ----------------------------------------------------------------- conversion
def fmt_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


CAN_KINDS = ("CAN_DataFrame", "CAN_RemoteFrame", "CAN_ErrorFrame")
NO_CAN_MSG = ("This file contains no raw CAN frames (only decoded signals), "
              "so it cannot be converted to BLF.")
CHUNK = 100_000   # frames read from the MF4 at a time: memory stays small


def can_groups(mdf):
    """(kind, group, channel index, frame count) of every CAN logging group."""
    out = []
    for kind in CAN_KINDS:
        for gi, ci in mdf.whereis(kind):
            out.append((kind, gi, ci, mdf.groups[gi].channel_group.cycles_nr))
    return out


def bus_base(mdf, groups):
    """0 if the logger numbers its buses from 0 (e.g. Vector VN16xx writes
    BusChannel 0 for CAN 1), else 1. Decided once for the whole file so that
    every MDF bus keeps its own BLF channel and they are never merged."""
    low = None
    for kind, gi, ci, total in groups:
        name = f"{kind}.BusChannel"
        if not total or not any(g == gi for g, _ in mdf.whereis(name)):
            continue
        for off in range(0, total, CHUNK):
            v = mdf.get(name, group=gi, raw=True, record_offset=off,
                        record_count=CHUNK).samples
            if len(v):
                m = int(v.min())
                low = m if low is None else min(low, m)
            if low == 0:
                return 0
    return 1


def _group_frames(mdf, kind, gi, ci, total, start, base=1):
    """Frames of one MDF bus-logging group, in time order, read CHUNK at a
    time so only one chunk is ever in memory."""
    import can
    from can.util import dlc2len

    for off in range(0, total, CHUNK):
        sig = mdf.get(kind, group=gi, index=ci, raw=True,
                      record_offset=off, record_count=CHUNK)
        rec, t = sig.samples, sig.timestamps
        names = set(rec.dtype.names or ())

        def col(field, default=None):
            name = f"{kind}.{field}"
            return rec[name] if name in names else default

        ids, data, dlc, dlen = col("ID"), col("DataBytes"), col("DLC"), \
            col("DataLength")
        ch, ide, dr = col("BusChannel"), col("IDE"), col("Dir")
        edl, brs, esi = col("EDL"), col("BRS"), col("ESI")
        remote, error = kind == "CAN_RemoteFrame", kind == "CAN_ErrorFrame"
        for i in range(len(t)):
            fd = bool(edl[i]) if edl is not None else False
            if dlen is not None:
                size = int(dlen[i])
            elif dlc is not None:
                size = dlc2len(int(dlc[i])) if fd else min(int(dlc[i]), 8)
            else:
                size = 0
            raw_id = int(ids[i]) if ids is not None else 0
            # many loggers set bit 31 of the ID to mark an extended (29-bit) ID
            aid = raw_id & 0x1FFFFFFF
            ext = bool(raw_id & 0x80000000) or (
                bool(ide[i]) if ide is not None else aid > 0x7FF)
            bus = int(ch[i]) if ch is not None else base
            yield can.Message(
                timestamp=start + float(t[i]), arbitration_id=aid,
                is_extended_id=ext,
                is_remote_frame=remote, is_error_frame=error, is_fd=fd,
                bitrate_switch=bool(brs[i]) if brs is not None else False,
                error_state_indicator=bool(esi[i]) if esi is not None else False,
                is_rx=not bool(dr[i]) if dr is not None else True,
                # python-can's BLF writer adds 1: MDF bus `base` -> CAN 1
                channel=bus - base,
                dlc=int(dlc[i]) if remote and dlc is not None else size,
                data=b"" if remote or data is None else bytes(data[i][:size]),
                check=False)
        del sig, rec, t


def iter_can_frames(mdf, groups=None, base=None):
    """Every raw CAN frame of the file (all groups, all buses), by time."""
    import heapq
    start = mdf.header.start_time.timestamp()
    groups = groups or can_groups(mdf)
    if base is None:
        base = bus_base(mdf, groups)
    streams = [_group_frames(mdf, kind, gi, ci, n, start, base)
               for kind, gi, ci, n in groups]
    return heapq.merge(*streams, key=lambda m: m.timestamp)


FRAME_TYPES = ("CAN data frames", "CAN FD data frames", "Remote frames", "Error frames")


def frame_type(m):
    if m.is_error_frame:
        return 3
    if m.is_remote_frame:
        return 2
    return 1 if m.is_fd else 0


def same_frame(a, b):
    if a.is_error_frame or b.is_error_frame:   # BLF keeps bus + time only
        return (a.is_error_frame == b.is_error_frame and a.channel == b.channel
                and abs(a.timestamp - b.timestamp) < 1e-6)
    return (a.arbitration_id == b.arbitration_id
            and a.is_extended_id == b.is_extended_id
            and a.is_remote_frame == b.is_remote_frame
            and a.is_error_frame == b.is_error_frame
            and a.is_fd == b.is_fd and a.bitrate_switch == b.bitrate_switch
            and a.is_rx == b.is_rx and a.channel == b.channel
            and bytes(a.data) == bytes(b.data)
            and abs(a.timestamp - b.timestamp) < 1e-6)


def convert_file(src, dst, progress=None, on_temp=None):
    """Read the raw CAN frames of `src` with asammdf, write them to a Vector
    BLF file `dst`. Works in chunks, so file size does not matter for memory.

    The result is written to a temporary file first, re-opened and compared
    frame by frame with the source, and only then renamed to `dst`, so a failed
    run never leaves a broken file. `progress(phase, done, total)` is called
    now and then; `on_temp(path)` gets the temporary file's name. Returns
    (frames_in, frames_out, fd_frames, buses, [(type, in, out), ...],
    unfinalized, {mdf bus: BLF CAN channel}).
    """
    import can
    from asammdf import MDF

    if os.path.exists(dst) and os.path.exists(src) and os.path.samefile(src, dst):
        raise ValueError("Output must be a different file than the input.")
    free = shutil.disk_usage(os.path.dirname(dst) or ".").free
    need = os.path.getsize(src) * 1.2
    if free < need:
        raise OSError(f"Not enough free disk space (need about "
                      f"{fmt_size(need)}, have {fmt_size(free)}).")
    report = progress or (lambda *a: None)

    with open(src, "rb") as f:
        unfinalized = f.read(8) == b"UnFinMF "
    # unique temp file, created exclusively (never follows a planted symlink,
    # never touches an existing file of the user)
    folder, name = os.path.split(os.path.abspath(dst))
    fd_tmp, tmp = tempfile.mkstemp(prefix=f".{name}.", suffix=".partial",
                                   dir=folder)
    try:
        if on_temp:
            on_temp(tmp)
        with MDF(src) as mdf:  # original is only read
            groups = can_groups(mdf)
            total = sum(g[3] for g in groups)
            if not total:
                raise ValueError(NO_CAN_MSG)
            base = bus_base(mdf, groups)
            frames_in = fd = 0
            buses = set()
            t_in = [0] * len(FRAME_TYPES)
            t_out = [0] * len(FRAME_TYPES)
            report("Writing", 0, total)
            with can.BLFWriter(os.fdopen(fd_tmp, "wb")) as out:
                fd_tmp = None
                for msg in iter_can_frames(mdf, groups, base):
                    out.on_message_received(msg)
                    frames_in += 1
                    fd += msg.is_fd
                    t_in[frame_type(msg)] += 1
                    buses.add(msg.channel)
                    if not frames_in % CHUNK:
                        report("Writing", frames_in, total)
            if frames_in != total:
                raise ValueError(f"The file lists {total:,} frames but only "
                                 f"{frames_in:,} could be read. It is damaged.")
            # re-open the result and compare every frame with the source
            frames_out = 0
            source = iter_can_frames(mdf, groups, base)
            report("Verifying", 0, frames_in)
            for got in can.BLFReader(tmp):
                exp = next(source, None)
                if exp is None or not same_frame(exp, got):
                    raise ValueError(f"Verification failed at frame "
                                     f"{frames_out + 1}: BLF does not match "
                                     f"the source.")
                frames_out += 1
                t_out[frame_type(got)] += 1
                if not frames_out % CHUNK:
                    report("Verifying", frames_out, frames_in)
            if frames_out != frames_in or next(source, None) is not None:
                raise ValueError(f"Verification failed: {frames_in} frames "
                                 f"written, {frames_out} read back.")
        os.replace(tmp, dst)
    finally:
        if fd_tmp is not None:
            os.close(fd_tmp)
        if os.path.lexists(tmp):
            os.remove(tmp)
    return (frames_in, frames_out, fd, len(buses),
            list(zip(FRAME_TYPES, t_in, t_out)), unfinalized,
            {b + base: b + 1 for b in sorted(buses)})


def memory_limit_bytes(src):
    """Safety limit for the converter process.

    A corrupted file can make the parser allocate memory without end. The limit
    is generous for real files (8x the file size, at least 2 GB) but never more
    than 60 % of the PC's RAM, so the PC cannot be starved by a bad file.
    """
    total = psutil.virtual_memory().total
    return int(min(max(2 * 1024 ** 3, 8 * os.path.getsize(src)), total * 0.6))


def _worker(src, dst, q):
    """Runs in a SEPARATE process, so a corrupted file that hangs or crashes
    the parser can be cancelled without freezing or killing the app."""
    try:
        q.put(("ok", convert_file(
            src, dst, lambda *p: q.put(("progress", p)),
            lambda path: q.put(("tmp", path)))))
    except BaseException as exc:
        q.put(("err", f"{type(exc).__name__}: {exc}"))


# ------------------------------------------------------------- file dialogs
def _gtk():
    """Linux only: the system (GTK) file chooser, same as the Files app.
    Returns None when it is not available (Windows, no PyGObject, no display);
    then the normal Tk dialog is used, which on Windows is already Explorer."""
    if not sys.platform.startswith("linux"):
        return None
    try:
        import gi
        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk
        if not Gtk.init_check(None)[0]:
            return None
        return Gtk
    except Exception:   # any problem -> fall back to the Tk dialog
        return None


def _gtk_dialog(Gtk, save, title, filetypes, initialdir=None,
                initialfile=None, defaultextension=None):
    action = Gtk.FileChooserAction.SAVE if save else Gtk.FileChooserAction.OPEN
    dlg = Gtk.FileChooserNative.new(title, None, action,
                                    "_Save" if save else "_Open", "_Cancel")
    for name, patterns in filetypes:
        flt = Gtk.FileFilter()
        flt.set_name(name)
        for pat in patterns.split():
            flt.add_pattern(pat)
            if pat != pat.upper():
                flt.add_pattern(pat.upper())
        dlg.add_filter(flt)
    if initialdir:
        dlg.set_current_folder(initialdir)
    if save:
        dlg.set_do_overwrite_confirmation(True)
        if initialfile:
            dlg.set_current_name(initialfile)
    path = dlg.get_filename() if dlg.run() == Gtk.ResponseType.ACCEPT else ""
    dlg.destroy()
    while Gtk.events_pending():   # let the dialog close on screen
        Gtk.main_iteration()
    path = path or ""
    if path and save and defaultextension and not os.path.splitext(path)[1]:
        path += defaultextension
    return path


def ask_open_file(**kw):
    Gtk = _gtk()
    if Gtk is None:
        return filedialog.askopenfilename(**kw)
    return _gtk_dialog(Gtk, False, **kw)


def ask_save_file(**kw):
    Gtk = _gtk()
    if Gtk is None:
        return filedialog.asksaveasfilename(**kw)
    return _gtk_dialog(Gtk, True, **kw)


# ------------------------------------------------------------------------ UI
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_NAME)
        self.icon_error = None
        self.set_icon()
        self.geometry("560x330")   # size used when the window is un-maximized
        self.minsize(560, 330)
        try:
            self.state("zoomed")   # open full size (Windows)
        except tk.TclError:
            try:
                self.attributes("-zoomed", True)   # Linux
            except tk.TclError:
                pass
        self.report_callback_exception = self.show_error

        self.src = None
        self.proc = None
        self.dst = ""
        self.q = None
        self.t0 = 0.0
        self.mem_limit = 0
        self.progress = None

        # same widgets as before, grouped so they stay centred when maximized
        box = ttk.Frame(self)
        box.place(relx=0.5, rely=0.42, anchor="center")
        pad = {"padx": 16, "pady": 6}
        try:   # StellarAI logo; a missing image must never stop the app
            self._logo = tk.PhotoImage(
                file=resource_path("assets/stellar_logo.png"))
            ttk.Label(box, image=self._logo).pack(**pad)
        except Exception as exc:
            self.icon_error = exc
        ttk.Label(box, text="DriveTech MF4U \u2192 BLF Converter",
                  font=("Segoe UI", 16, "bold")).pack(**pad)

        self.select_btn = ttk.Button(box, text="1. Select MF4U file...",
                                     command=self.pick_file)
        self.select_btn.pack(**pad)
        self.file_lbl = ttk.Label(box, text="No file selected",
                                  wraplength=520, foreground="gray")
        self.file_lbl.pack(**pad)

        self.convert_btn = ttk.Button(box, text="2. Convert to BLF",
                                      command=self.start, state="disabled")
        self.convert_btn.pack(**pad)

        self.view_btn = ttk.Button(box, text="3. View BLF frames",
                                   command=self.open_viewer, state="disabled")
        self.view_btn.pack(**pad)

        self.bar = ttk.Progressbar(box, mode="indeterminate", length=400)
        self.bar.pack(**pad)

        self.result = tk.Label(box, text="", justify="left",
                               font=("Consolas", 10))
        self.result.pack(**pad)

    def set_icon(self):
        """Window / taskbar icon. A missing icon file must never stop the app."""
        try:
            if os.name == "nt":
                self.iconbitmap(default=resource_path("assets/stellar.ico"))
            else:
                self._icon = tk.PhotoImage(
                    file=resource_path("assets/stellar_icon.png"))
                self.iconphoto(True, self._icon)
        except Exception as exc:   # keep the reason; never stop the app
            self.icon_error = exc

    def show_error(self, exc_type, exc, tb):
        messagebox.showerror("Unexpected error", f"{exc_type.__name__}: {exc}")

    # ---- step 1: choose the file (system file chooser)
    def pick_file(self):
        path = ask_open_file(
            title="Select MF4U file",
            filetypes=[("MF4U file", "*.mf4u")])
        if path and not path.lower().endswith(".mf4u"):
            messagebox.showerror("Wrong file type",
                                 "Please select a .mf4u file.")
            return
        if path:
            self.src = path
            self.file_lbl.config(text=path, foreground="black")
            self.convert_btn.config(state="normal")
            self.view_btn.config(state="disabled")
            self.result.config(text="")

    # ---- step 2: convert
    def start(self):
        if self.proc is not None:      # button shows "Cancel" while running
            self.cancel()
            return
        base = os.path.splitext(os.path.basename(self.src))[0]
        default = base + ".blf"
        if os.path.normcase(os.path.join(os.path.dirname(self.src), default)) \
                == os.path.normcase(self.src):
            default = base + "_converted.blf"
        dst = ask_save_file(
            title="Save BLF file as",
            initialdir=os.path.dirname(self.src), initialfile=default,
            defaultextension=".blf", filetypes=[("BLF file", "*.blf")])
        if not dst:
            return
        if os.path.normcase(os.path.abspath(dst)) == os.path.normcase(
                os.path.abspath(self.src)):
            messagebox.showerror("Error", "Output must be a different file "
                                 "than the input.")
            return
        self.dst = dst
        self.mem_limit = memory_limit_bytes(self.src)
        self.select_btn.config(state="disabled")
        self.view_btn.config(state="disabled")
        self.convert_btn.config(text="Cancel")
        self.result.config(text="Converting... please wait", fg="black")
        self.bar.start(12)
        ctx = mp.get_context("spawn")
        self.q = ctx.Queue()
        self.t0 = time.time()
        self.progress = None
        self.tmp = None
        self.proc = ctx.Process(target=_worker, args=(self.src, dst, self.q),
                                daemon=True)
        self.proc.start()
        self.after(150, self.poll)

    def cancel(self):
        if self.proc is not None and self.proc.is_alive():
            self.proc.terminate()
            self.proc.join(3)
        self.proc = None
        self.cleanup_partial()
        self.finish_ui()
        self.result.config(text="Cancelled. No output file was created.",
                           fg="black")

    def over_memory_limit(self):
        """Stop the converter if it uses more memory than allowed."""
        try:
            used = psutil.Process(self.proc.pid).memory_info().rss
        except psutil.Error:
            return False
        if used <= self.mem_limit:
            return False
        self.proc.terminate()
        self.proc.join(3)
        self.proc = None
        self.cleanup_partial()
        self.finish_ui()
        self.result.config(
            text=("Stopped for safety: the converter used more than "
                  f"{fmt_size(self.mem_limit)} of memory.\n"
                  "The file is most likely corrupted. No output file was "
                  "created."), fg="red")
        return True

    def cleanup_partial(self):
        """Remove the temp file of a killed converter (it cannot do it)."""
        if self.q is not None:
            try:
                self.drain(block=False)      # pick up a late "tmp" message
            except (OSError, ValueError, EOFError):
                pass
        tmp, self.tmp = getattr(self, "tmp", None), None
        try:
            if tmp and os.path.lexists(tmp):
                os.remove(tmp)
        except OSError:
            pass

    def finish_ui(self):
        self.bar.stop()
        self.select_btn.config(state="normal")
        self.convert_btn.config(text="2. Convert to BLF", state="normal")

    def poll(self):
        # UI thread: safely picks up progress and the result from the
        # conversion process.
        if self.proc is None:          # cancelled
            return
        final = self.drain(block=False)
        if final is None:
            if self.proc.is_alive():
                if self.over_memory_limit():
                    return
                secs = int(time.time() - self.t0)
                text = f"Converting... please wait ({secs} s)"
                if self.progress:
                    phase, n, total = self.progress
                    pct = int(100 * n / total) if total else 0
                    text = (f"{phase} frames: {pct}%  ({n:,} of {total:,})"
                            f"  -  {secs} s")
                self.result.config(text=text, fg="black")
                self.after(300, self.poll)
                return
            final = self.drain(block=True)   # process ended: look once more
            if final is None:
                self.proc = None
                self.cleanup_partial()
                self.done(None, "The converter stopped unexpectedly. "
                          "The file may be corrupted.")
                return
        self.proc.join(3)
        self.proc = None
        kind, payload = final
        if kind == "ok":
            self.done(payload, None)
        else:
            self.done(None, payload)

    def drain(self, block):
        """Read all waiting messages; keep the latest progress, return the
        final ("ok"/"err", payload) if it has arrived."""
        deadline = time.time() + 1
        while True:
            try:
                if block:
                    kind, payload = self.q.get(
                        timeout=max(0.05, deadline - time.time()))
                else:
                    kind, payload = self.q.get_nowait()
            except queue.Empty:
                return None
            if kind == "tmp":
                self.tmp = payload
            elif kind != "progress":
                return kind, payload
            else:
                self.progress = payload

    def done(self, counts, error):
        self.finish_ui()
        if error is not None:
            self.result.config(text=f"Conversion failed:\n{error}", fg="red")
            return
        fi, fo, fd, buses, types, unfinalized, bus_map = counts
        ok = fi == fo and all(i == o for _, i, o in types)
        same = "OK - all frames match" if ok else \
            "WARNING - frame counts differ"
        rows = "".join(f"{name:<20}{i:>12,}{o:>12,}\n" for name, i, o in types)
        self.result.config(
            text=(f"Done! Saved to:\n{self.dst}\n\n"
                  f"{'Frame type':<20}{'In (MF4U)':>12}{'Out (BLF)':>12}\n"
                  f"{rows}"
                  f"{'-' * 44}\n"
                  f"{'Total':<20}{fi:>12,}{fo:>12,}\n\n"
                  f"CAN buses   :  {buses}  ("
                  + ", ".join(f"MDF bus {m} -> CAN {c}" for m, c in bus_map.items())
                  + f")\n{same}"
                  + ("\n\nNote: the input file was not finalized by the logger.\n"
                     "If the recording was cut off (power loss, card removed),\n"
                     "frames after the cut are not in the file and cannot be\n"
                     "converted." if unfinalized else "")),
            fg="green" if same.startswith("OK") else "orange")
        self.view_btn.config(state="normal")

    # ---- step 3: look at the converted file (read only)
    def open_viewer(self):
        if self.dst and os.path.exists(self.dst):
            Viewer(self, self.dst)


# -------------------------------------------------------------------- viewer
PAGE_SIZE = 1000
LOAD_BATCH = 50_000   # frames read per UI tick while the viewer loads
EXT, FD, RTR, ERR, TX = 1, 2, 4, 8, 16   # flag bits of a viewer row


def row_dtype():
    import numpy as np
    return np.dtype([("t", "f8"), ("ch", "u1"), ("id", "u4"), ("fl", "u1"),
                     ("dlc", "u1"), ("n", "u1"), ("data", "u1", (64,))])


def fmt_id(fid, flags):
    return f"{fid:08X}" if flags & EXT else f"{fid:03X}"


def fmt_type(flags):
    if flags & ERR:
        return "Error"
    if flags & RTR:
        return "Remote"
    return "CAN FD" if flags & FD else "CAN"


class Viewer(tk.Toplevel):
    """Read-only window: the frames of a BLF file, 1000 rows per page.

    The BLF is read once, in small batches, into fixed-size rows in a
    temporary file; each page then reads only its own 1000 rows from disk.
    So memory stays small even for files with millions of frames.
    """

    COLS = (("i", "#", 90), ("t", "Time (s)", 120), ("ch", "Channel", 70),
            ("id", "ID", 100), ("type", "Type", 70), ("dir", "Dir", 50),
            ("dlc", "DLC", 50), ("data", "Data (hex)", 420))

    def __init__(self, master, path):
        super().__init__(master)
        import tempfile
        import can
        self.title("BLF Viewer - " + os.path.basename(path))
        self.geometry("1100x650")
        self.minsize(800, 400)
        self.protocol("WM_DELETE_WINDOW", self.close)
        try:
            self.reader = iter(can.BLFReader(path))
        except Exception:
            self.destroy()            # no empty window; the error is shown
            raise
        fd, self.tmp = tempfile.mkstemp(suffix=".blfview")
        self.fh = os.fdopen(fd, "wb")
        self.dtype = row_dtype()
        self.count, self.t0, self.rows = 0, None, None
        self.view = None              # row numbers matching the ID filter
        self.page = 0

        top = ttk.Frame(self, padding=(8, 8, 8, 0))
        top.pack(fill="x")
        ttk.Label(top, text=path, foreground="gray").pack(side="left")
        self.count_lbl = ttk.Label(top, text="Loading frames...")
        self.count_lbl.pack(side="right")

        row = ttk.Frame(self, padding=(8, 6, 8, 0))
        row.pack(fill="x")
        ttk.Label(row, text="Filter by ID (hex):").pack(side="left")
        self.search = tk.StringVar()
        self.search_ent = ttk.Entry(row, textvariable=self.search, width=16,
                                    state="disabled")
        self.search_ent.pack(side="left", padx=4)
        self.search_ent.bind("<Return>", lambda e: self.apply_filter())
        ttk.Label(row, text="(press Enter)", foreground="gray").pack(
            side="left")

        body = ttk.Frame(self, padding=8)
        body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(body, columns=[c[0] for c in self.COLS],
                                 show="headings", selectmode="browse")
        for key, title, width in self.COLS:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="w",
                             stretch=key == "data")
        sy = ttk.Scrollbar(body, orient="vertical", command=self.tree.yview)
        sx = ttk.Scrollbar(body, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        sy.grid(row=0, column=1, sticky="ns")
        sx.grid(row=1, column=0, sticky="ew")
        body.rowconfigure(0, weight=1)
        body.columnconfigure(0, weight=1)

        nav = ttk.Frame(self, padding=(8, 0, 8, 8))
        nav.pack(fill="x")
        self.nav_btns = [
            ttk.Button(nav, text="|< First", command=lambda: self.go(0)),
            ttk.Button(nav, text="< Prev",
                       command=lambda: self.go(self.page - 1)),
            ttk.Button(nav, text="Next >",
                       command=lambda: self.go(self.page + 1)),
            ttk.Button(nav, text="Last >|",
                       command=lambda: self.go(self.pages() - 1))]
        for b in self.nav_btns:
            b.pack(side="left", padx=2)
            b.config(state="disabled")
        ttk.Label(nav, text="  Page").pack(side="left")
        self.page_var = tk.StringVar()
        ent = ttk.Entry(nav, textvariable=self.page_var, width=9)
        ent.pack(side="left", padx=4)
        ent.bind("<Return>", self.jump)
        self.page_lbl = ttk.Label(nav, text="")
        self.page_lbl.pack(side="left")
        self.after(10, self.load_batch)

    # ---- loading (in small batches so the window stays usable)
    def load_batch(self):
        import numpy as np
        if self.fh is None:           # window closed while loading
            return
        buf = np.zeros(LOAD_BATCH, self.dtype)
        n = 0
        try:
            for m in self.reader:
                if self.t0 is None:
                    self.t0 = m.timestamp
                data = bytes(m.data)[:64]
                fl = (EXT * m.is_extended_id | FD * m.is_fd
                      | RTR * m.is_remote_frame | ERR * m.is_error_frame
                      | TX * (not m.is_rx))
                r = buf[n]
                r["t"], r["ch"], r["id"], r["fl"] = \
                    m.timestamp - self.t0, (m.channel or 0) + 1, \
                    m.arbitration_id, fl
                r["dlc"], r["n"] = m.dlc, len(data)
                r["data"][:len(data)] = np.frombuffer(data, "u1")
                n += 1
                if n == LOAD_BATCH:
                    break
        except Exception as exc:      # damaged BLF: show what was read
            self.count_lbl.config(text=f"Stopped: {type(exc).__name__}")
            n_done = True
        else:
            n_done = n < LOAD_BATCH
        buf[:n].tofile(self.fh)
        self.count += n
        if not n_done:
            self.count_lbl.config(text=f"Loading frames... {self.count:,}")
            self.after(1, self.load_batch)
            return
        self.fh.close()
        self.fh = False               # loaded
        if self.count:
            self.rows = np.memmap(self.tmp, dtype=self.dtype, mode="r",
                                  shape=(self.count,))
        if not self.count_lbl.cget("text").startswith("Stopped"):
            self.count_lbl.config(text=f"{self.count:,} frames")
        self.search_ent.config(state="normal")
        self.show_page()

    # ---- paging
    def total(self):
        return self.count if self.view is None else len(self.view)

    def pages(self):
        return max(1, -(-self.total() // PAGE_SIZE))

    def apply_filter(self):
        import numpy as np
        text = self.search.get().strip().upper().replace("0X", "")
        if not text or self.rows is None:
            self.view = None
        else:
            hits = []
            for a in range(0, self.count, 1_000_000):   # chunked scan
                part = self.rows[a:a + 1_000_000]
                key = part["id"].astype("u8") | \
                    ((part["fl"] & EXT).astype("u8") << 32)
                uniq = np.unique(key)
                ok = [k for k in uniq
                      if text in fmt_id(int(k) & 0xFFFFFFFF, int(k >> 32))]
                hits.append(np.nonzero(np.isin(key, ok))[0].astype("u8") + a)
            self.view = np.concatenate(hits) if hits else np.zeros(0, "u8")
        self.page = 0
        self.show_page()

    def go(self, page):
        if 0 <= page < self.pages():
            self.page = page
            self.show_page()

    def jump(self, _event=None):
        try:
            self.go(int(self.page_var.get().replace(",", "")) - 1)
        except ValueError:
            pass
        self.page_var.set(str(self.page + 1))

    def show_page(self):
        self.tree.delete(*self.tree.get_children())
        total, pages = self.total(), self.pages()
        start = self.page * PAGE_SIZE
        end = min(start + PAGE_SIZE, total)
        if end > start:
            idx = range(start, end) if self.view is None \
                else self.view[start:end]
            page = self.rows[start:end] if self.view is None \
                else self.rows[idx]
            for k, r in enumerate(page):
                fl = int(r["fl"])
                self.tree.insert("", "end", values=(
                    int(idx[k]) + 1, f"{float(r['t']):.6f}",
                    f"CAN {int(r['ch'])}", fmt_id(int(r["id"]), fl),
                    fmt_type(fl), "Tx" if fl & TX else "Rx", int(r["dlc"]),
                    bytes(r["data"][:int(r["n"])]).hex(" ").upper()))
        self.tree.yview_moveto(0)
        self.page_var.set(str(self.page + 1))
        self.page_lbl.config(text=f"of {pages:,}    rows "
                             f"{start + 1 if total else 0:,}-{end:,} "
                             f"of {total:,}")
        first, last = self.page == 0, self.page >= pages - 1
        for b, off in zip(self.nav_btns, (first, first, last, last)):
            b.config(state="disabled" if off else "normal")

    def close(self):
        if self.fh:
            self.fh.close()
        self.fh = None
        self.rows = None              # release the memory map first
        try:
            os.remove(self.tmp)
        except OSError:
            pass
        self.destroy()


if __name__ == "__main__":
    mp.freeze_support()   # required for the packaged .exe
    for _name in ("stdout", "stderr"):   # a windowed .exe has no console
        if getattr(sys, _name) is None:
            setattr(sys, _name, open(os.devnull, "w"))
    App().mainloop()
