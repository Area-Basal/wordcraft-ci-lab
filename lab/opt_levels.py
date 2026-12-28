"""Lab only. On one machine: today's build profile against the two lines, the four crates that paid one by one, and #8266.
The arms share the target folder: the profile is part of each unit's hash, so their files stay apart."""
import collections, glob, json, os, re, subprocess, sys, time
try: import resource
except ImportError: resource = None
DRY = os.environ.get("LAB_DRY") == "1"
LINUX = sys.platform.startswith("linux")
T0 = lambda *ps: [x for p in ps for x in ("--config", f"profile.test.package.{p}.opt-level=0")]
w = lambda *ps: T0(*(f"wordcraft-{p}" for p in ps))
# One crate at a time against today's profile. The small ones, which compile in seconds, go together.
CRATES = {
    "ui-egui": w("ui-egui"), "engine": w("engine"), "docx": w("docx"), "doc": w("doc"), "layout": w("layout"),
    "validate": w("validate"), "docbin": w("docbin"),
    "small": w("formats", "pdf", "render", "fonts", "geom", "zotero", "mcp", "control-key", "cli", "web") + T0("wordcraft", "xtask"),
}
ARMS = {
    "today": [], "ui": w("ui-egui"), "four": w("ui-egui", "engine", "docx", "docbin"),
    # storytold/wordcraft#8266 as it stands: the dev profile, which the test profile inherits.
    "pr8266": ["--config", "profile.dev.opt-level=0"] + [x for p in ("render", "layout", "fonts", "doc") for x in ("--config", f"profile.dev.package.wordcraft-{p}.opt-level=1")],
}
ALL = ["--workspace", "--lib", "--bins", "--tests"]
PRINT = ["-p", "wordcraft", "-p", "wordcraft-ui-egui"]
say = lambda **k: print("LAB " + json.dumps(k), flush=True)

CPU = 0.0
def used():
    if resource is None: return 0.0
    r = resource.getrusage(resource.RUSAGE_CHILDREN); return r.ru_utime + r.ru_stime

def run(cmd, log):
    global CPU
    s = time.time(); c = used()
    if DRY:
        print(" ".join(cmd)); return 0, 0.0, ""
    with open(log, "w", encoding="utf-8", errors="replace") as f:
        code = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
    CPU = round(used() - c, 1)
    return code, time.time() - s, open(log, encoding="utf-8", errors="replace").read()

def stamp(crate):
    # As in CI, the test programs of the interface and the apps are never in the cache.
    files = [f"crates/{crate}/src/lib.rs", "crates/ui-egui/src/tests.rs"]
    for p in ("crates/ui-egui/tests/*.rs", "crates/ui-egui/tests/*/main.rs", "apps/*/src/main.rs", "apps/*/tests/*.rs", "apps/*/tests/*/main.rs"):
        files += glob.glob(p)
    for f in files:
        if not DRY:
            with open(f, "a", encoding="utf-8", newline="\n") as h: h.write(f"\n// lab {time.time_ns()}\n")

def build(arm, what, label):
    code, t, out = run(["cargo", "test", "--locked", *ARMS[arm], *what, "--no-run"], f"lab/{arm}-{label}.log")
    say(step="build", arm=arm, change=label, seconds=round(t, 1), cpu=CPU, crates=len(re.findall(r"Compiling (?:wordcraft|xtask)", out)), ok=code == 0)
    if code: print(out[-6000:]); sys.exit("build failed")

def tests(arm, n):
    cmd = ["cargo", "nextest", "run", "--locked", *ARMS[arm], *ALL, "--profile", "ci", "--no-fail-fast"] if LINUX else ["cargo", "test", "--locked", *ARMS[arm], *PRINT, "--no-fail-fast"]
    code, t, out = run(cmd, f"lab/{arm}-tests{n}.log")
    out = re.sub(r"\x1b\[[0-9;]*m", "", out)
    by = collections.Counter()
    for m in re.finditer(r"PASS \[ *([\d.]+)s\] \([ \d/]+\) (\S+)", out): by[m[2].split("::")[0]] += float(m[1])
    by = {k: round(v, 1) for k, v in by.most_common(8)}
    passed = sum(map(int, re.findall(r"(\d+) passed", out)))
    say(step="tests", arm=arm, n=n, seconds=round(t, 1), cpu=CPU, by_crate=by, passed=passed, ok=code == 0, inner=[float(x) for x in re.findall(r"finished in ([\d.]+)s", out)][:6])
    if code:
        print("\n".join(l for l in out.split("\n") if re.search(r"FAILED|panicked|overflow|FAIL |SIG|exit code", l))[:6000])
    return code == 0

def size(arm):
    """What the gate's cache keeps of the workspace: libraries and test programs, without the executables ci.yml leaves out."""
    if DRY: return
    drop = ("/apps/wordcraft#", "/apps/wordcraft-cli#", "/apps/wordcraft-web#", "/crates/ui-egui#")
    out = subprocess.run(["cargo", "test", "--locked", *ARMS[arm], *ALL, "--no-run", "--message-format", "json"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
    keep, names = {}, {}
    for l in out.split("\n"):
        if not l.startswith("{"): continue
        m = json.loads(l)
        if m.get("reason") != "compiler-artifact" or not m["package_id"].startswith("path+file"): continue
        dropped = any(d in m["package_id"].replace("\\", "/") for d in drop)
        for f in m["filenames"] + ([m["executable"]] if m.get("executable") else []):
            if os.path.exists(f) and not (dropped and f == m.get("executable")): keep[f] = os.path.getsize(f)
    z = subprocess.run("xargs -0 cat | zstd -3 -T0 -c | wc -c", shell=True, input="\0".join(keep), capture_output=True, text=True)
    say(step="size", arm=arm, files=len(keep), mb=round(sum(keep.values()) / 1e6), compressed_mb=round(int(z.stdout or 0) / 1e6, 1))

what = ALL if LINUX else PRINT
names = list(ARMS); r = int(os.environ.get("LAB_REP", "1")) - 1
order = names if r % 2 == 0 else names[::-1]
say(step="start", system=sys.platform, order=order, cpus=os.cpu_count())
for a in names:
    build(a, what, "cold")
    if LINUX:
        try: size(a)
        except Exception as e: say(step="size", arm=a, error=repr(e))
if LINUX:
    for c in ("validate", "ui-egui", "engine"):
        for a in order: stamp(c); build(a, what, c)
good = True
for n in (1, 2):
    for a in (order if n == 1 else order[::-1]):
        stamp("doc"); build(a, what, "doc" if LINUX else "printing")
        ok = tests(a, n); good = good and ok
say(step="end", good=good)
