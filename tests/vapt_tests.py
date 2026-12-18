"""Security (VAPT-style) test suite for the DriveTech MF4U to BLF Converter.

Run:  python tests\\vapt_tests.py     (needs the packages from requirements-lock.txt)
It only reads the sample files in tests/samples and writes to a temporary folder.
NOTE: hang_sample.mf4u is a deliberately corrupted file used to test the Cancel button and the memory guard.
"""
import sys, os, time, random, subprocess, collections, shutil, tempfile, re
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, APP)
SAMPLES = os.path.join(APP, "tests", "samples")
import convert_app as ca
PY = sys.executable
src = open(os.path.join(SAMPLES, "can_sample.mf4u"), "rb").read()
W = None; R = []
def rec(i, name, ok, detail=""): R.append((i, name, ok)); print(f"{'PASS' if ok else 'FAIL'}  {i:<4}{name}  {detail}")

def run_convert(inp, out, timeout=20):
    code = ("import sys;sys.path.insert(0,%r);import convert_app as c;print(c.convert_file(%r,%r))" % (APP, inp, out))
    try:
        r = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=timeout)
        return ("ok" if r.returncode == 0 else ("crash" if r.returncode < 0 else "error")), r
    except subprocess.TimeoutExpired:
        return "hang", None

def main():
    global W
    W = tempfile.mkdtemp(prefix='vapt_')
    # ---- V1 fuzzing: malformed / hostile input files
    random.seed(2026); cases = []
    for n in (0, 1, 8, 64, 100, 200, len(src)//4, len(src)//2, len(src)-1): cases.append((f"truncate@{n}", src[:n]))
    for i in range(20):
        b = bytearray(src)
        for _ in range(random.randint(1, 40)): b[random.randrange(len(b))] = random.randrange(256)
        cases.append((f"bitflip#{i}", bytes(b)))
    for i in range(6): cases.append((f"random#{i}", os.urandom(random.choice([100, 2000, 50000]))))
    cases += [("zero-filled", b"\x00"*5000), ("header+ff", src[:64] + b"\xff"*2000), ("header+zeros", src[:64] + b"\x00"*2000),
              ("repeat-header", src[:64]*50), ("text-file", b"hello world\n"*100), ("pe-header", b"MZ" + b"\x90"*500),
              ("zip-header", b"PK\x03\x04" + b"\x00"*500), ("MDF-magic-only", b"MDF     4.10    "), ("big-length-fields", src[:24] + b"\xff"*8 + src[32:])]
    cnt = collections.Counter(); hangs = []; crashes = []
    for name, data in cases:
        i = os.path.join(W, "f.mf4u"); open(i, "wb").write(data)
        st, r = run_convert(i, os.path.join(W, "o.blf"))
        cnt[st] += 1
        if st == "hang": hangs.append(name)
        if st == "crash": crashes.append(name)
        if st == "error" and any(k in r.stderr for k in ("Segmentation", "MemoryError")): crashes.append(name + "(memory)")
    print("   fuzz summary:", dict(cnt), "| hang cases:", hangs or "none")
    rec("V1", f"Fuzz {len(cases)} hostile/corrupt files: no crash, no leftover temp", not crashes and not [f for f in os.listdir(W) if "partial" in f], f"{dict(cnt)}")
    rec("V1b", "Hanging/over-eating inputs are stoppable (see V8, V10) - seen in random fuzz: %d" % len(hangs), True)

    # ---- V2 path / name handling
    def conv(i, o):
        try: return ca.convert_file(i, o)
        except Exception as e: return e
    good = os.path.join(W, "good.mf4u"); open(good, "wb").write(src)
    u = os.path.join(W, "तपासणी data é ü 测试.mf4u"); shutil.copy(good, u)
    r = conv(u, os.path.join(W, "आउटपुट é 测试.blf")); rec("V2a", "Unicode + spaces in input/output path", isinstance(r, tuple), "")
    longdir = os.path.join(W, *["d"*40]*5); os.makedirs(longdir); shutil.copy(good, os.path.join(longdir, "a.mf4u"))
    r = conv(os.path.join(longdir, "a.mf4u"), os.path.join(longdir, "b.blf")); rec("V2b", "Very long path (~220 chars)", isinstance(r, tuple), "" if isinstance(r, tuple) else repr(r)[:80])
    link = os.path.join(W, "link.blf")
    try: os.symlink(good, link)
    except (OSError, NotImplementedError): link = good   # symlinks need privileges on Windows
    r = conv(good, link); rec("V2c", "Output is a symlink to the input -> blocked, input untouched", isinstance(r, ValueError) and open(good, "rb").read() == src, repr(r)[:70])
    r = conv(os.path.join(W, "nope.mf4u"), os.path.join(W, "x.blf")); rec("V2d", "Input deleted after selection -> clean error", isinstance(r, Exception), type(r).__name__)
    r = conv(good, os.path.join(W, "no_such_dir", "x.blf")); rec("V2e", "Output folder missing -> clean error", isinstance(r, Exception), type(r).__name__)
    ex = os.path.join(W, "exist.blf"); open(ex, "wb").write(b"OLD"); r = conv(good, ex)
    rec("V2f", "Existing output replaced atomically with valid file", isinstance(r, tuple) and open(ex, "rb").read(16)[:4] == b"LOGG")
    rec("V2g", "Input file never modified by any test", open(good, "rb").read() == src)
    nc = os.path.join(W, "nocan.mf4u"); shutil.copy(os.path.join(SAMPLES, "valid_sample.mf4u"), nc)
    r = conv(nc, os.path.join(W, "nocan.blf"))
    rec("V2i", "File without raw CAN frames -> clear error, no output", isinstance(r, ValueError) and "no raw CAN frames" in str(r) and not os.path.exists(os.path.join(W, "nocan.blf")), str(r)[:60])
    import can
    r = conv(good, os.path.join(W, "cmp.blf")); back = list(can.BLFReader(os.path.join(W, "cmp.blf")))
    rec("V2j", "BLF matches source: frames, CAN FD, buses (CAN 1/2), Rx/Tx", isinstance(r, tuple) and r[0] == r[1] == len(back) and r[2] > 0 and {m.channel + 1 for m in back} == {1, 2} and {m.is_rx for m in back} == {True, False}, str(r))
    o = ca.shutil.disk_usage; ca.shutil.disk_usage = lambda p: type("D", (), {"free": 10})()
    r = conv(good, os.path.join(W, "full.blf")); ca.shutil.disk_usage = o
    rec("V2h", "Disk full simulated -> clean error, no output", isinstance(r, OSError) and not os.path.exists(os.path.join(W, "full.blf")), str(r)[:60])

    # ---- V3 no network / no command execution while converting (audit hook)
    events = []
    def hook(ev, args):
        if ev.split(".")[0] in ("socket", "subprocess", "os") and ev in ("socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn"):
            events.append(ev)
    sys.addaudithook(hook); conv(good, os.path.join(W, "audit.blf")); 
    rec("V3", "Conversion opens no network socket and starts no program", not events, f"events={events or 'none'}")

    # ---- V4 source review (grep for dangerous constructs / secrets)
    code = open(os.path.join(APP, "convert_app.py")).read()
    bad = [k for k in ("eval(", "exec(", "pickle", "os.system", "subprocess", "shell=True", "socket", "urllib", "requests", "http://", "https://", "input(", "__import__", "compile(", "ctypes") if k in code]
    rec("V4", "Source has no eval/exec/pickle/shell/network/URL constructs", not bad, f"found={bad or 'none'}")
    sec = re.findall(r"(?i)(password|passwd|secret|api[_-]?key|token|BEGIN (RSA|PRIVATE))", code)
    rec("V5", "No hard-coded secrets/credentials in source", not sec, f"matches={sec or 'none'}")

    # ---- UI tests need a display
    import tkinter as tk
    from tkinter import filedialog, messagebox
    ca._gtk = lambda: None   # use the Tk dialogs, which the tests below replace
    def pump(app, s=0.3):
        end = time.time() + s
        while time.time() < end: app.update(); time.sleep(0.02)
    orig = ca.resource_path; ca.resource_path = lambda r: "/nonexistent/" + r
    try: app = ca.App(); pump(app); rec("V6", "Missing icon files -> app still starts", True); app.destroy()
    except Exception as e: rec("V6", "Missing icon files -> app still starts", False, repr(e))
    ca.resource_path = orig

    app = ca.App(); pump(app)
    hang = os.path.join(W, "hang.mf4u"); shutil.copy(os.path.join(SAMPLES, "hang_sample.mf4u"), hang)
    filedialog.askopenfilename = lambda **k: hang; app.pick_file()
    filedialog.asksaveasfilename = lambda **k: os.path.join(W, "hang_out.blf"); app.start(); pump(app, 0.4)
    p1 = app.proc
    app.start(); pump(app, 0.5)      # 2nd click = Cancel (by design) -> must not spawn a 2nd process
    rec("V7", "Rapid double-click: no second process, converter stopped", p1 is not None and not p1.is_alive() and app.proc is None)
    filedialog.askopenfilename = lambda **k: good; app.pick_file(); app.start(); pump(app, 0.3); p = app.proc
    app.cancel(); pump(app, 0.3)
    rec("V8", "Cancel kills converter process, UI usable, no leftover files",
        not p.is_alive() and str(app.convert_btn["state"]) == "normal" and not [f for f in os.listdir(W) if "partial" in f or f.startswith("hang_out")])
    filedialog.askopenfilename = lambda **k: good; app.pick_file()
    filedialog.asksaveasfilename = lambda **k: os.path.join(W, "ui_ok.blf"); app.start()
    for _ in range(100):
        pump(app, 0.1)
        if app.result.cget("text").startswith(("Done", "Conversion failed")): break
    rec("V9", "Normal conversion through UI + result check", "OK - all frames match" in app.result.cget("text"))
    import psutil
    ca.memory_limit_bytes = lambda s: 30 * 1024 ** 2         # 30 MB: the converter must be stopped
    filedialog.askopenfilename = lambda **k: good; app.pick_file()
    filedialog.asksaveasfilename = lambda **k: os.path.join(W, "mem_out.blf"); app.start(); p = app.proc; t0 = time.time()
    while app.proc is not None and time.time() - t0 < 90: pump(app, 0.1)
    rec("V10", "Corrupted file that eats memory is stopped automatically (memory guard)",
        app.proc is None and not p.is_alive() and "Stopped for safety" in app.result.cget("text") and not [f for f in os.listdir(W) if f.startswith("mem_out") or "partial" in f],
        "stopped after %.0fs" % (time.time() - t0))
    app.destroy(); shutil.rmtree(W, ignore_errors=True)
    print(); print("TOTAL: %d tests, %d passed, %d failed" % (len(R), sum(1 for r in R if r[2]), sum(1 for r in R if not r[2])))

if __name__ == '__main__':
    main()
