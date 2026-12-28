"""Lab only: MailCraft's CI builds, measured on one machine.
own    every workspace crate again, as in each pull request today (the cache keeps other people's crates only)
warm   after a change in one crate, with the compiled workspace crates kept
tests  the part's whole test suite"""
import collections, json, os, re, subprocess, sys, time
DRY = os.environ.get("LAB_DRY") == "1"; PART = os.environ.get("LAB_PART", "all"); WIN = os.name == "nt"
P = lambda *ps: [x for p in ps for x in ("--package", f"mailcraft-{p}")]
NAMED = {"core": ("engine", "model", "ews"), "ui": ("ui-egui",)}
REST = ["--workspace"] + [x for ps in NAMED.values() for p in ps for x in ("--exclude", f"mailcraft-{p}")]
WHAT = {"all": ["--workspace"], "rest": REST, "keylock": P("keylock"), "rest-no-keylock": REST + ["--exclude", "mailcraft-keylock"], **{k: P(*v) for k, v in NAMED.items()}}[PART]
O0 = [x for p in ("engine", "ui-egui") for x in ("--config", f"profile.test.package.mailcraft-{p}.opt-level=0")]
ARMS = {"plain": [], "opt0": O0}; ARMS = {a: ARMS[a] for a in os.environ.get("LAB_ARMS", "plain,opt0").split(",")}
say = lambda **k: print("LAB " + json.dumps(dict(part=PART, **k)), flush=True)
git = lambda *a: subprocess.run(["git", *a], capture_output=True, check=True).stdout.decode("utf-8").split("\0")
SRC = [f for f in git("ls-files", "-z") if f.endswith((".rs", ".toml", ".po")) and not f.startswith("fuzz/")]

def run(cmd, log):
    s = time.time()
    if DRY: print(" ".join(cmd)); return 0, 0.0, ""
    with open(log, "w", encoding="utf-8", errors="replace") as f: code = subprocess.run(cmd, stdout=f, stderr=subprocess.STDOUT).returncode
    return code, time.time() - s, re.sub(r"\x1b\[[0-9;]*m", "", open(log, encoding="utf-8", errors="replace").read())
def touch(files):
    now = time.time()
    for f in files: os.utime(f, (now, now))
def build(arm, label):
    code, t, out = run(["cargo", "nextest", "list", "--locked", *ARMS[arm], *WHAT], f"lab/{arm}-{label}.log")
    say(step="build", arm=arm, what=label, seconds=round(t, 1), crates=len(re.findall(r"Compiling (?:mailcraft|xtask)", out)), ok=code == 0)
    if code: print(out[-5000:]); sys.exit("build failed")
def tests(arm):
    code, t, out = run(["cargo", "nextest", "run", "--locked", *ARMS[arm], *WHAT, "--no-fail-fast"], f"lab/{arm}-tests.log")
    by = collections.Counter()
    for m in re.finditer(r"(?:PASS|FAIL) \[ *([\d.]+)s\] \([ \d/]+\) (\S+)", out): by[m[2].split("::")[0]] += float(m[1])
    s = re.search(r"Summary \[ *([\d.]+)s\] .*", out)
    say(step="tests", arm=arm, seconds=round(t, 1), summary=s and s[0][:120], by_crate={k: round(v) for k, v in by.most_common(8)}, ok=code == 0)
    if code: print("\n".join(sorted({l[:200] for l in out.split("\n") if re.search(r" FAIL \[", l)}))[:4000])
def size(arm):
    if DRY or WIN: return
    r = subprocess.run("find target/debug \\( -path '*mailcraft*' -o -path '*xtask*' \\) -type f -not -name '*.log' -print0 | tee lab/own.list | xargs -0 cat | zstd -3 -T0 -c | wc -c; tr '\\0' '\\n' < lab/own.list | xargs -d '\\n' stat -c %s | awk '{s+=$1} END {print s}'", shell=True, capture_output=True, text=True).stdout.split()
    say(step="size", arm=arm, compressed_mb=round(int(r[0]) / 1e6), mb=round(int(float(r[1])) / 1e6))

say(step="start", system=sys.platform, cpus=os.cpu_count(), arms=list(ARMS), debug=os.environ.get("CARGO_PROFILE_TEST_DEBUG", "as today"))
first = True
for a in ARMS:
    build(a, "cold")
    if first: size(a); first = False
for a in ARMS: touch(SRC); build(a, "own")
for c in ("engine", "ui-egui", "model", "net", "i18n"):
    if PART in ("keylock",): break
    for a in ARMS: touch([f"crates/{c}/src/lib.rs"]); build(a, f"warm {c}")
# the last touch left the other arm behind
for a in ARMS: build(a, "again"); tests(a)
say(step="end")
