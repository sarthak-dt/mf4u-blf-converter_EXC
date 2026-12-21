"""Accuracy / robustness unit tests for the MF4U -> BLF converter.

Run:  python -m unittest tests.test_accuracy -v

Ground truth comes from synthetic MDF files built here with known frames; the BLF
output is decoded with tests/blf_reference_reader.py (independent of python-can).
Optional: set MF4U_REAL_FILES to a os.pathsep-separated list of real logger files
to also check them (they are only read, never copied into the repo).
"""
import os
import shutil
import sys
import tempfile
import unittest

import numpy as np
from asammdf import MDF, Signal

APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP)
sys.path.insert(0, os.path.join(APP, "tests"))
import convert_app as ca                      # noqa: E402
from blf_reference_reader import read_blf     # noqa: E402

LEN2DLC = {12: 9, 16: 10, 20: 11, 24: 12, 32: 13, 48: 14, 64: 15}


def _arr(kind, n, fields):
    dt = [(f"{kind}.{name}", typ) if not shape else (f"{kind}.{name}", typ, shape)
          for name, typ, shape in fields]
    return np.zeros(n, dt)


def make_mdf(path, frames, with_bus=True, id_bit31=False, start_offset=0.0):
    """Write a sorted MDF 4.10 file holding `frames` (list of dicts).

    Each frame: t, kind ('data'|'remote'|'error'), bus, id, ext, fd, brs, esi,
    tx, data (bytes), dlc.
    """
    m = MDF(version="4.10")
    groups = {"data": "CAN_DataFrame", "remote": "CAN_RemoteFrame",
              "error": "CAN_ErrorFrame"}
    for key, kind in groups.items():
        fr = [f for f in frames if f["kind"] == key]
        if not fr:
            continue
        fields = [("ID", "u4", None), ("IDE", "u1", None), ("DLC", "u1", None),
                  ("DataLength", "u1", None), ("Dir", "u1", None),
                  ("EDL", "u1", None), ("BRS", "u1", None), ("ESI", "u1", None),
                  ("DataBytes", "u1", (64,))]
        if key == "error":
            fields = [("ErrorType", "u1", None)]
        if with_bus:
            fields.insert(0, ("BusChannel", "u1", None))
        a = _arr(kind, len(fr), fields)
        for i, f in enumerate(fr):
            if with_bus:
                a[f"{kind}.BusChannel"][i] = f["bus"]
            if key == "error":
                continue
            raw_id = f["id"] | (0x80000000 if (id_bit31 and f["ext"]) else 0)
            a[f"{kind}.ID"][i] = raw_id
            a[f"{kind}.IDE"][i] = 0 if id_bit31 else f["ext"]
            a[f"{kind}.DLC"][i] = f["dlc"]
            a[f"{kind}.DataLength"][i] = len(f["data"])
            a[f"{kind}.Dir"][i] = f["tx"]
            a[f"{kind}.EDL"][i] = f["fd"]
            a[f"{kind}.BRS"][i] = f["brs"]
            a[f"{kind}.ESI"][i] = f["esi"]
            a[f"{kind}.DataBytes"][i][:len(f["data"])] = list(f["data"])
        t = np.array([f["t"] for f in fr]) + start_offset
        m.append([Signal(a, t, name=kind)])
    tmp = os.path.splitext(path)[0] + "_gen.mf4"   # asammdf forces .mf4
    m.save(tmp, overwrite=True)
    m.close()
    os.replace(tmp, path)
    return path


def random_frames(n, buses, seed=1):
    rng = np.random.default_rng(seed)
    out = []
    for i in range(n):
        kind = rng.choice(["data"] * 8 + ["remote", "error"])
        fd = bool(rng.integers(0, 2)) and kind == "data"
        ext = bool(rng.integers(0, 2))
        cid = int(rng.integers(0x800, 0x1FFFFFFF)) if ext else int(rng.integers(0, 0x800))
        if kind == "data":
            size = int(rng.choice([0, 1, 8, 12, 16, 20, 24, 32, 48, 64])) if fd \
                else int(rng.integers(0, 9))
            data = bytes(rng.integers(0, 256, size, dtype=np.uint8))
            dlc = LEN2DLC.get(size, size)
        else:
            data, size = b"", 0
            dlc = int(rng.integers(0, 9)) if kind == "remote" else 0
        out.append(dict(t=i * 0.001 + float(rng.random()) * 1e-4, kind=kind,
                        bus=int(buses[i % len(buses)]), id=cid, ext=ext, fd=fd,
                        brs=fd and bool(rng.integers(0, 2)),
                        esi=fd and bool(rng.integers(0, 2)),
                        tx=bool(rng.integers(0, 2)), data=data, dlc=dlc))
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.w = tempfile.mkdtemp(prefix="acc_")

    def tearDown(self):
        shutil.rmtree(self.w, ignore_errors=True)

    def p(self, name):
        return os.path.join(self.w, name)

    def convert(self, frames, **kw):
        src = make_mdf(self.p("in.mf4u"), frames, **kw)
        dst = self.p("out.blf")
        res = ca.convert_file(src, dst)
        return res, read_blf(dst)[1]

    def assertFramesEqual(self, truth, got, bus_of=lambda f: f["bus"]):
        self.assertEqual(len(truth), len(got), "frame count")
        t0 = truth[0]["t"]
        g0 = got[0]["t_ns"]
        for i, (e, g) in enumerate(zip(truth, got)):
            msg = f"frame {i}: expected {e}, got {g}"
            self.assertEqual(g["bus"], bus_of(e), msg)
            self.assertEqual(g["error"], e["kind"] == "error", msg)
            self.assertAlmostEqual((g["t_ns"] - g0) / 1e9, e["t"] - t0, delta=2e-6, msg=msg)
            if e["kind"] == "error":
                continue                      # BLF keeps only channel + time
            self.assertEqual(g["id"], e["id"], msg)
            self.assertEqual(g["ext"], e["ext"], msg)
            self.assertEqual(g["remote"], e["kind"] == "remote", msg)
            self.assertEqual(g["fd"], e["fd"], msg)
            self.assertEqual(g["brs"], e["brs"], msg)
            self.assertEqual(g["esi"], e["esi"], msg)
            self.assertEqual(g["tx"], e["tx"], msg)
            self.assertEqual(g["dlc"], e["dlc"], msg)
            self.assertEqual(g["data"], e["data"], msg)


class Accuracy(Base):
    def test_all_types_flags_payloads(self):
        fr = random_frames(3000, [1, 2])
        res, got = self.convert(fr)
        self.assertFramesEqual(fr, got)
        self.assertEqual(res[0], len(fr))
        types = {name: (i, o) for name, i, o in res[4]}
        self.assertEqual(types["Error frames"][0], sum(f["kind"] == "error" for f in fr))
        self.assertEqual(types["Remote frames"][0], sum(f["kind"] == "remote" for f in fr))

    def test_bus_numbers_1_to_255_kept(self):
        buses = [1, 2, 3, 4, 5, 8, 9, 15, 16, 17, 32, 64, 128, 255]
        fr = random_frames(len(buses) * 20, buses, seed=2)
        _, got = self.convert(fr)
        self.assertFramesEqual(fr, got)
        self.assertEqual({g["bus"] for g in got}, set(buses))

    def test_bus_zero_not_merged_with_bus_one(self):
        """A logger that counts buses from 0 must not get bus 0 and 1 merged."""
        fr = random_frames(200, [0, 1], seed=3)
        _, got = self.convert(fr)
        self.assertFramesEqual(fr, got, bus_of=lambda f: f["bus"] + 1)
        self.assertEqual({g["bus"] for g in got}, {1, 2},
                         "MDF bus 0 and bus 1 must become CAN 1 and CAN 2")

    def test_missing_bus_channel_defaults_to_can1(self):
        fr = random_frames(100, [1], seed=4)
        _, got = self.convert(fr, with_bus=False)
        self.assertFramesEqual(fr, got)

    def test_extended_flag_in_id_bit31(self):
        fr = random_frames(500, [1], seed=5)
        _, got = self.convert(fr, id_bit31=True)
        self.assertFramesEqual(fr, got)

    def test_absolute_start_time(self):
        fr = random_frames(10, [1], seed=6)
        src = make_mdf(self.p("in.mf4u"), fr)
        ca.convert_file(src, self.p("o.blf"))
        import can
        with MDF(src) as m:
            expect = m.header.start_time.timestamp() + fr[0]["t"]
        first = next(iter(can.BLFReader(self.p("o.blf")))).timestamp
        self.assertAlmostEqual(first, expect, delta=1e-3)


class BadInput(Base):
    def test_empty_mdf_rejected(self):
        m = MDF(version="4.10"); m.save(self.p("e.mf4"), overwrite=True); m.close()
        with self.assertRaises(ValueError):
            ca.convert_file(self.p("e.mf4"), self.p("e.blf"))
        self.assertFalse(os.path.exists(self.p("e.blf")))

    def test_zero_byte_file(self):
        open(self.p("z.mf4u"), "wb").close()
        with self.assertRaises(Exception):
            ca.convert_file(self.p("z.mf4u"), self.p("z.blf"))
        self.assertEqual(os.listdir(self.w), ["z.mf4u"])

    def test_truncated_finalized_file_errors(self):
        src = make_mdf(self.p("t.mf4u"), random_frames(500, [1]))
        b = open(src, "rb").read()
        for frac in (0.3, 0.6, 0.9, 0.99):
            open(src, "wb").write(b[:int(len(b) * frac)])
            with self.assertRaises(Exception, msg=f"cut at {frac}"):
                ca.convert_file(src, self.p("t.blf"))
            self.assertFalse(os.path.exists(self.p("t.blf")))
            self.assertFalse([f for f in os.listdir(self.w) if f.endswith(".partial")])

    def test_fuzzed_can_file_no_leftovers(self):
        src = open(os.path.join(APP, "tests", "samples", "can_sample.mf4u"), "rb").read()
        rng = np.random.default_rng(2026)
        outcomes = {"ok": 0, "error": 0}
        for i in range(40):
            b = bytearray(src)
            for _ in range(int(rng.integers(1, 30))):
                b[int(rng.integers(0, len(b)))] = int(rng.integers(0, 256))
            open(self.p("f.mf4u"), "wb").write(bytes(b))
            try:
                res = ca.convert_file(self.p("f.mf4u"), self.p("f.blf"))
                outcomes["ok"] += 1
                self.assertEqual(res[0], res[1])
                read_blf(self.p("f.blf"))           # output must be parseable
            except (MemoryError, RecursionError):
                raise
            except Exception:
                outcomes["error"] += 1
            self.assertFalse([f for f in os.listdir(self.w) if f.endswith(".partial")])
        print("  fuzz outcomes:", outcomes, file=sys.stderr)


class Paths(Base):
    def setUp(self):
        super().setUp()
        self.src = make_mdf(self.p("in.mf4u"), random_frames(50, [1]))
        self.orig = open(self.src, "rb").read()

    def tearDown(self):
        self.assertEqual(open(self.src, "rb").read(), self.orig, "input changed")
        super().tearDown()

    def test_output_is_directory(self):
        os.mkdir(self.p("d.blf"))
        with self.assertRaises(Exception):
            ca.convert_file(self.src, self.p("d.blf"))
        self.assertFalse([f for f in os.listdir(self.w) if f.endswith(".partial")])

    def test_output_same_as_input(self):
        with self.assertRaises(ValueError):
            ca.convert_file(self.src, self.src)

    def test_hardlink_to_input_blocked(self):
        os.link(self.src, self.p("hard.blf"))
        with self.assertRaises(ValueError):
            ca.convert_file(self.src, self.p("hard.blf"))

    def test_readonly_output_folder(self):
        if os.name == "nt" or os.geteuid() == 0:
            self.skipTest("POSIX non-root only")
        ro = self.p("ro"); os.mkdir(ro); os.chmod(ro, 0o500)
        try:
            with self.assertRaises(OSError):
                ca.convert_file(self.src, os.path.join(ro, "x.blf"))
        finally:
            os.chmod(ro, 0o700)

    def test_planted_symlink_at_temp_path_does_not_overwrite_target(self):
        """Someone with write access to the output folder plants
        out.partial.blf -> victim. The victim must not be overwritten."""
        victim = self.p("victim.txt")
        open(victim, "wb").write(b"IMPORTANT")
        os.symlink(victim, self.p("out.partial.blf"))
        try:
            ca.convert_file(self.src, self.p("out.blf"))
        except Exception:
            pass
        self.assertEqual(open(victim, "rb").read(), b"IMPORTANT")

    def test_existing_user_file_with_temp_name_untouched(self):
        keep = self.p("out.partial.blf")
        open(keep, "wb").write(b"USER FILE")
        ca.convert_file(self.src, self.p("out.blf"))
        self.assertTrue(os.path.exists(keep) and open(keep, "rb").read() == b"USER FILE",
                        "a user's file named <output>.partial.blf was overwritten/deleted")


class TempCleanup(Base):
    def test_error_midway_leaves_nothing(self):
        src = make_mdf(self.p("in.mf4u"), random_frames(300, [1]))
        real = ca._group_frames

        def broken(*a, **k):
            for n, m in enumerate(real(*a, **k)):
                if n == 100:
                    raise RuntimeError("boom")
                yield m
        ca._group_frames = broken
        try:
            with self.assertRaises(RuntimeError):
                ca.convert_file(src, self.p("out.blf"))
        finally:
            ca._group_frames = real
        self.assertEqual(sorted(os.listdir(self.w)), ["in.mf4u"])

    def test_verification_mismatch_reported_not_saved(self):
        src = make_mdf(self.p("in.mf4u"), random_frames(300, [1]))
        real = ca.same_frame
        ca.same_frame = lambda a, b: False
        try:
            with self.assertRaises(ValueError):
                ca.convert_file(src, self.p("out.blf"))
        finally:
            ca.same_frame = real
        self.assertEqual(sorted(os.listdir(self.w)), ["in.mf4u"])

    def test_killed_worker_temp_removed_by_ui_cleanup(self):
        import multiprocessing as mp
        import time
        fr = random_frames(200_000, [1, 2], seed=9)
        src = make_mdf(self.p("big.mf4u"), fr)
        dst = self.p("big.blf")
        ctx = mp.get_context("spawn")
        q = ctx.Queue()
        p = ctx.Process(target=ca._worker, args=(src, dst, q), daemon=True)
        p.start()
        t0 = time.time()
        tmp = None
        while time.time() - t0 < 60:
            tmp = next((os.path.join(self.w, f) for f in os.listdir(self.w)
                        if f.endswith(".partial") and os.path.getsize(
                            os.path.join(self.w, f)) > 0), None)
            if tmp:
                break
            time.sleep(0.05)
        self.assertTrue(os.path.exists(tmp), "worker never started writing")
        p.terminate(); p.join(5)
        self.assertTrue(os.path.exists(tmp), "temp left after kill (expected)")
        fake = type("A", (), {"dst": dst, "q": q, "tmp": None, "progress": None})()
        fake.drain = lambda block: ca.App.drain(fake, block)
        ca.App.cleanup_partial(fake)
        self.assertFalse(os.path.exists(tmp))
        self.assertFalse(os.path.exists(dst))


class UnfinalizedInput(Base):
    def test_unfinalized_file_flagged(self):
        """An unfinalized (UnFinMF) file may have been cut off by the logger. The
        result must say so instead of a plain 'all frames match'."""
        files = [f for f in os.environ.get("MF4U_REAL_FILES", "").split(os.pathsep) if f]
        unfin = [f for f in files if open(f, "rb").read(8) == b"UnFinMF "]
        if not unfin:
            self.skipTest("set MF4U_REAL_FILES to an unfinalized logger file")
        b = open(unfin[0], "rb").read()
        cut = self.p("cut.mf4u")
        open(cut, "wb").write(b[:len(b) // 2])
        res = ca.convert_file(cut, self.p("cut.blf"))
        self.assertTrue(len(res) > 5 and res[5], "unfinalized input not reported")


class RealFiles(Base):
    def test_real_files_against_reference_reader(self):
        files = [f for f in os.environ.get("MF4U_REAL_FILES", "").split(os.pathsep) if f]
        if not files:
            self.skipTest("set MF4U_REAL_FILES")
        for f in files:
            with self.subTest(file=os.path.basename(f)):
                res = ca.convert_file(f, self.p("r.blf"))
                _, got = read_blf(self.p("r.blf"))
                self.assertEqual(res[0], len(got))
                with MDF(f) as m:
                    exp = list(ca.iter_can_frames(m))
                for i, (e, g) in enumerate(zip(exp, got)):
                    self.assertEqual(g["bus"], e.channel + 1, i)
                    self.assertEqual(g["error"], e.is_error_frame, i)
                    if not e.is_error_frame:
                        self.assertEqual((g["id"], g["ext"], g["data"], g["tx"], g["fd"]),
                                         (e.arbitration_id, e.is_extended_id,
                                          bytes(e.data), not e.is_rx, e.is_fd), i)
                    # raw MDF bus number vs BLF channel
                with MDF(f) as m:
                    for kind, gi, ci, n in ca.can_groups(m):
                        if not n:
                            continue
                        s = m.get(kind, group=gi, index=ci, raw=True)
                        name = f"{kind}.BusChannel"
                        if name in (s.samples.dtype.names or ()):
                            mdf_buses = set(int(x) for x in np.unique(s.samples[name]))
                            blf_buses = {g["bus"] for g in got
                                         if g["error"] == (kind == "CAN_ErrorFrame")}
                            base = 0 if 0 in mdf_buses else 1
                            self.assertEqual({b - base + 1 for b in mdf_buses},
                                             blf_buses, kind)


if __name__ == "__main__":
    unittest.main(verbosity=2)
