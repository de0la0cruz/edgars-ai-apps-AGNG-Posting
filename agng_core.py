#!/usr/bin/env python3
"""AGNG Posting core: queue, ledger, schedule, state, mirror. Python 3.9+, stdlib only.
No passwords, tokens or cookies are ever read into, written by, or logged by this module."""
import csv, glob, hashlib, json, os, re, shutil, subprocess, time, uuid
from datetime import datetime, timezone, timedelta
from pathlib import Path

APP = Path(__file__).resolve().parent
NAME = "AGNG Posting"
VERSION = "1.0.0"
CFG = json.loads((APP / "config" / "hosts.json").read_text())
PCFG = json.loads((APP / "config" / "platforms.json").read_text())
HOST = (os.environ.get("AGNG_HOST") or (APP / "config" / "HOST").read_text()).strip()
H = CFG["hosts"][HOST]
MASTER = CFG["master"]
IS_MASTER = HOST == MASTER
STATE = APP / "state"; CONTROL = STATE / "control"; RUNS = STATE / "runs"
INBOX = APP / "inbox"; OUTBOX = APP / "outbox"; DATA = APP / "data"
for d in (STATE, CONTROL, RUNS, INBOX, OUTBOX):
    d.mkdir(parents=True, exist_ok=True)
ORDER = PCFG["order"]
PLAT = PCFG["platforms"]
try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/Detroit")
except Exception:  # pragma: no cover
    ET = timezone(timedelta(hours=-5))

def X(p):
    return Path(os.path.expanduser(p))

def now_utc():
    return datetime.now(timezone.utc)

def iso():
    return now_utc().isoformat(timespec="seconds")

def et_label(dt=None):
    dt = dt or now_utc()
    return dt.astimezone(ET).strftime("%a %b %d, %-I:%M %p ET")

def parse_ts(s):
    if not s:
        return None
    s = str(s).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ET)
        return dt
    except Exception:
        pass
    m = re.match(r"(\d{4}-\d\d-\d\d) (\d\d?):(\d\d):(\d\d) ?(AM|PM)", s)
    if m:
        try:
            dt = datetime.strptime(" ".join(m.groups()), "%Y-%m-%d %I %M %S %p")
            return dt.replace(tzinfo=ET)
        except Exception:
            return None
    return None

def read_jsonl(path):
    out = []
    p = Path(path)
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
            if isinstance(r, dict):
                out.append(r)
        except Exception:
            continue
    return out

def append_jsonl(path, row):
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()

def write_atomic(path, text):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

# ---------------------------------------------------------------- settings
DEFAULT_SETTINGS = {
    "rhizome_first": True,
    "vm_holds": [91, 99, 119],
    "vm_batch_cap": 200,
    "batch_break_after_posts": 100,
    "batch_break_hours": 8,
    "batch1_done_break_days": 0,
    "per_platform_break": False,   # the 100/8h break is counted on memos (X + both IGs), not per platform
    "ig_caption_max": 2200,
    "threads_part_max": 500,
    "bsky_part_max": 300,
    "yt_desc_max": 5000,
    "dispatch_tick_s": 20,
    "seed_counts": {"bluesky": 50},
    "rhizome_owner": "rhizome-lane",
    "memos_after_rhizome": True,
    "vm_include": [16, 91],
    "vm_unskip": {},          # {"91": ["x", ...]}: owner overrode an earlier driver SKIPPED row on these platforms
    "caption_overrides": {},  # {"136": "text"}: owner-chosen caption used verbatim on every platform
}

def settings():
    p = STATE / "settings.json"
    s = dict(DEFAULT_SETTINGS)
    if p.exists():
        try:
            s.update(json.loads(p.read_text()))
        except Exception:
            pass
    return s

def save_settings(upd):
    s = settings()
    for k, v in upd.items():
        if k in DEFAULT_SETTINGS:
            s[k] = v
    write_atomic(STATE / "settings.json", json.dumps(s, indent=1))
    return s

def plat_overrides():
    p = STATE / "platform_overrides.json"
    try:
        return json.loads(p.read_text()) if p.exists() else {}
    except Exception:
        return {}

def platform(pid):
    d = dict(PLAT[pid]); d.update(plat_overrides().get(pid, {})); d["id"] = pid
    return d

# ---------------------------------------------------------------- normalization
PLAT_ALIASES = {
    "x": "x", "twitter": "x", "fb": "facebook", "facebook": "facebook",
    "instagram_pure_atheologist": "instagram_pure_atheologist",
    "instagram_edgar.dela.cruz": "instagram_edgar.dela.cruz",
    "threads": "threads", "bluesky": "bluesky", "youtube": "youtube",
    "truthsocial": "truthsocial", "truth_social": "truthsocial", "truth": "truthsocial",
}

def norm_platform(r):
    p = str(r.get("platform") or r.get("Platform") or "").strip().lower()
    acct = str(r.get("account") or "").lower()
    if p == "instagram":
        return "instagram_edgar.dela.cruz" if "edgar" in acct else "instagram_pure_atheologist"
    return PLAT_ALIASES.get(p)

def norm_item(r, rh_hint=False):
    """Return item key 'vmNNN' (catalog position) or 'rhNNN' (Rhizome), or None.
    rh_hint: the row comes from a Rhizome lane file, so bare numbers mean Rhizome items."""
    if rh_hint:
        for k in ("item", "memo", "memo_id", "N"):
            m = re.search(r"(\d{1,3})\s*$", str(r.get(k, "")))
            if m:
                return "rh%03d" % int(m.group(1))
    blob = " ".join(str(r.get(k, "")) for k in ("item", "memo", "memo_id", "kind", "title", "series"))
    m = re.search(r"rhizome\D{0,6}(\d{1,3})", blob, re.I) or re.match(r"rh(\d{1,3})$", str(r.get("item", "")))
    if m:
        return "rh%03d" % int(m.group(1))
    if r.get("position") not in (None, ""):
        try:
            return "vm%03d" % int(r["position"])
        except Exception:
            pass
    for k in ("item", "memo", "memo_id", "N"):
        v = str(r.get(k, "")).strip()
        m = re.fullmatch(r"vm(\d{1,4})", v)
        if m:
            return "vm%03d" % int(m.group(1))
        if k == "item":
            continue
        if re.fullmatch(r"\d{1,4}", v):
            return "vm%03d" % int(v)
        m = re.fullmatch(r"pos(\d{1,4})", v)
        if m:
            return "vm%03d" % int(m.group(1))
    return None

def norm_status(r):
    s = str(r.get("status") or "").strip().upper()
    note = (str(r.get("note") or "") + " " + str(r.get("error") or "")).lower()
    if s in ("POSTED", "PASS"):
        return "posted"
    if s == "UNCERTAIN":
        return "uncertain"
    if s == "CLAIMED":
        return "claimed"
    if s == "SKIPPED" or "length_skip" in note:
        return "skipped"
    if s in ("RATE_LIMITED", "BLOCKED"):
        return "blocked"
    if s in ("FAILED", "ERROR"):
        return "failed"
    if s == "DRYRUN":
        return "dryrun"
    return s.lower() or "note"

def ledger_rows_from(path, source):
    rows = []
    for r in read_jsonl(path):
        pl = norm_platform(r)
        it = norm_item(r, rh_hint="rhizome" in str(path).lower())
        if not pl or str(r.get("status", "")).upper() in ("BLOCKED_PREP", "DRYRUN"):
            continue
        url = r.get("permalink") or r.get("url") or ""
        if not url and isinstance(r.get("urls"), list) and r["urls"]:
            url = r["urls"][0]
        ts = r.get("ts") or r.get("ingested_at") or r.get("ts_et") or ""
        rows.append({"item": it or ("legacy:" + str(r.get("memo_id") or r.get("memo") or "?")),
                     "platform": pl, "status": norm_status(r), "url": url, "ts": ts,
                     "title": r.get("title", ""), "source": source,
                     "note": str(r.get("note") or "")[:240]})
    return rows

def local_ledger():
    rows = []
    for pat in H.get("ledgers", []):
        for f in sorted(glob.glob(os.path.expanduser(pat))):
            rows += ledger_rows_from(f, "%s:%s" % (HOST, f.replace(str(Path.home()), "~")))
    rows += ledger_rows_from(STATE / "results.jsonl", "%s:agng-posting" % HOST)
    rows += ledger_rows_from(STATE / "claims.jsonl", "%s:agng-claims" % HOST)
    return rows

def dedupe_rows(rows):
    seen = set(); out = []
    for r in rows:
        k = (r["item"], r["platform"], r["status"], r.get("url") or r.get("source"))
        if k in seen:
            continue
        seen.add(k); out.append(r)
    return out

TAKEN = ("posted", "uncertain", "claimed", "posting")
RANK = {"posted": 6, "uncertain": 5, "posting": 4, "claimed": 4, "skipped": 3, "blocked": 2, "failed": 1}

def index_ledger(rows):
    """(item, platform) -> best row."""
    idx = {}
    for r in rows:
        k = (r["item"], r["platform"])
        cur = idx.get(k)
        if cur is None or RANK.get(r["status"], 0) > RANK.get(cur["status"], 0):
            idx[k] = r
    return idx

# ---------------------------------------------------------------- catalog / queue
def catalog():
    out = {}
    p = DATA / "ARCHIVE_CATALOG.csv"
    if p.exists():
        with p.open(encoding="utf-8") as f:
            for row in csv.DictReader(f):
                try:
                    n = int(row["position"])
                except Exception:
                    continue
                out[n] = {"title": row.get("title", ""), "date_et": row.get("date_et", ""),
                          "duration_s": float(row.get("duration_s") or 0)}
    return out

def find_vm_pack(n):
    """Local pack folder for voice memo n, or None. Never copies anything."""
    pp = "%03d" % n
    for base in H.get("packs", []):
        d = X(base) / ("pos" + pp)
        if d.is_dir():
            vids = real_videos(d.glob("*.mp4"))
            if not vids:
                continue  # a lane already moved/deleted this pack's video; try the next pack folder
            return {"dir": str(d), "video": str(vids[0]),
                    "files": sorted(x.name for x in d.iterdir() if x.is_file())}
    return None

def vm_queue_url(n):
    q = H.get("queue_urls")
    if not q or not X(q).exists():
        return ""
    for line in X(q).read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0].isdigit() and int(parts[0]) == n:
            return parts[1]
    return ""

def real_videos(paths):
    """Real video files only: skip macOS AppleDouble stubs ('._name.mp4') and anything 100 KB or smaller."""
    out = []
    for v in paths:
        v = str(v)
        b = os.path.basename(v)
        try:
            if b.startswith("._") or os.path.getsize(v) <= 100 * 1024:
                continue
        except OSError:
            continue
        out.append(v)
    # prefer the memo's own vmNNN.mp4 name when present
    return sorted(out, key=lambda v: (not re.fullmatch(r"vm\d{3}\.mp4", os.path.basename(v)), v))

def rhizome_items():
    found = {}
    # Rendered Rhizome lane packs (art + captions) take precedence over the raw zip videos.
    for base in H.get("rhizome_packs", []):
        for d in sorted(glob.glob(os.path.join(os.path.expanduser(base), "pos[0-9][0-9][0-9]"))):
            n = int(d[-3:])
            vids = real_videos(glob.glob(os.path.join(d, "*.mp4")))
            cap = os.path.join(d, "caption.txt")
            if not vids:
                continue
            title = ""
            for f in ("title.txt", "caption.txt"):
                fp = os.path.join(d, f)
                if os.path.exists(fp):
                    lines = [l.strip() for l in Path(fp).read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
                    if lines:
                        title = lines[1] if len(lines) > 1 else lines[0]
                        break
            found[n] = {"video": vids[0], "caption": cap if os.path.exists(cap) else "", "title": title,
                        "folder": os.path.basename(os.path.dirname(d)) + "/" + os.path.basename(d), "pack": d,
                        "bytes": os.path.getsize(vids[0])}
    for base in H.get("rhizome", []):
        for mp4 in real_videos(glob.glob(os.path.join(os.path.expanduser(base), "**", "AGNG-Rhizome-*.mp4"), recursive=True)):
            m = re.search(r"AGNG-Rhizome-(\d{3})\.mp4$", mp4)
            if not m:
                continue
            n = int(m.group(1))
            cap = mp4[:-4] + "-caption.txt"
            if n not in found:
                title = ""
                if os.path.exists(cap):
                    lines = [l.strip() for l in Path(cap).read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()]
                    title = lines[1] if len(lines) > 1 else (lines[0] if lines else "")
                found[n] = {"video": mp4, "caption": cap if os.path.exists(cap) else "", "title": title,
                            "folder": os.path.basename(os.path.dirname(mp4)),
                            "bytes": os.path.getsize(mp4)}
    return found

# ---------------------------------------------------------------- text shaping (verbatim)
def cut_et_cetera(text, limit):
    text = text.strip()
    if len(text) <= limit:
        return text
    tail = " … et cetera"
    cut = text[: limit - len(tail)]
    sp = cut.rfind(" ")
    if sp > limit * 0.6:
        cut = cut[:sp]
    return cut.rstrip() + tail

def split_parts(text, limit, number=True):
    """Minimal threading: as few parts as possible, split at sentence/space, numbered (i/n)."""
    text = text.strip()
    if len(text) <= limit:
        return [text]
    def split_at(lim):
        parts, rest = [], text
        while rest:
            if len(rest) <= lim:
                parts.append(rest.strip()); break
            w = rest[:lim]
            cut = max(w.rfind(". "), w.rfind("? "), w.rfind("! "), w.rfind("\n"))
            if cut < lim * 0.4:
                cut = w.rfind(" ")
            if cut < lim * 0.3:
                cut = lim - 1
            parts.append(rest[:cut + 1].strip()); rest = rest[cut + 1:].lstrip()
        return [p for p in parts if p]
    parts = split_at(limit - 8 if number else limit)
    if number and len(parts) > 1:
        n = len(parts)
        parts = ["%s (%d/%d)" % (p, i, n) for i, p in enumerate(parts, 1)]
    return parts

def ffprobe_duration(path):
    exe = X(H.get("ffprobe", "ffprobe"))
    exe = str(exe) if exe.exists() else (shutil.which("ffprobe") or "")
    if not exe or not path or not os.path.exists(path):
        return None
    try:
        out = subprocess.run([exe, "-v", "error", "-show_entries", "format=duration", "-of",
                              "default=nw=1:nk=1", path], capture_output=True, text=True, timeout=30).stdout
        return float(out.strip())
    except Exception:
        return None

# ---------------------------------------------------------------- lanes, controls, credentials flags
def pid_alive(pid):
    try:
        os.kill(int(pid), 0); return True
    except Exception:
        return False

def lanes_state():
    out = {}
    for name, ln in H.get("lanes", {}).items():
        d = X(ln["dir"])
        pid = ""
        pf = d / ln["pidfile"] if ln.get("pidfile") else None
        if pf and pf.exists():
            pid = pf.read_text().strip()
        stop = d / "STOP"
        cur = ""
        for f in sorted(d.glob("*_last.txt"), key=lambda x: x.stat().st_mtime, reverse=True)[:1]:
            cur = f.name.replace("_last.txt", "")
        running = bool(pid) and pid_alive(pid)
        if not running and ln.get("match"):
            m = proc_matching(ln["match"])
            if m:
                running, pid = True, m[0]
        out[name] = {"host": HOST, "dir": ln["dir"], "platforms": ln["platforms"], "pid": pid,
                     "owner": ln.get("owner", "existing driver"),
                     "running": running, "stop_file": stop.exists(),
                     "stop_note": stop.read_text()[:300] if stop.exists() else "",
                     "last_job": cur}
    return out

def proc_matching(needle):
    try:
        out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    me = str(os.getpid())
    hits = []
    for line in out.splitlines():
        line = line.strip()
        pid = line.split()[0] if line else ""
        if needle in line and pid != me and "ps -axo" not in line and "grep" not in line and "AGNG-Posting" not in line and "agng-posting" not in line:
            hits.append(pid)
    return hits

def other_codex_jobs():
    """Count codex computer-use jobs on this host not started by AGNG Posting (Chrome is exclusive)."""
    try:
        out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return []
    mine = {str(r.get("pid")) for r in read_jsonl(STATE / "jobs.jsonl")}
    jobs = []
    for line in out.splitlines():
        line = line.strip()
        if "codex exec" in line and "computer_use" in line:
            pid = line.split()[0]
            if pid not in mine:
                jobs.append(pid)
    return jobs

def control_flags():
    return {"dispatch_on": (CONTROL / "DISPATCH_ON").exists(),
            "live": (CONTROL / "LIVE").exists(),
            "stopped": sorted(p.name[5:] for p in CONTROL.glob("STOP_*")),
            "onboarded": (STATE / "ONBOARDED").exists()}

KEYCHAIN_SERVICES = [
    ("bluesky", "edgarinthemoment.bsky.social", "App password used by the Bluesky API adapter (required for live Bluesky posting from this Mac)."),
    ("x", "@pornotheologist", "Optional: kept for your own re-sign-in. Adapters never type passwords."),
    ("facebook", "AntiGod NotGod", "Optional: Facebook login (also used for Instagram 'Continue with Facebook'). Adapters never type it."),
    ("instagram", "@pure_atheologist", "Optional: Instagram signs in with Continue with Facebook. Adapters never type it."),
    ("instagram", "@edgar.dela.cruz", "Optional: Instagram signs in with Continue with Facebook. Adapters never type it."),
    ("threads", "@pure_atheologist", "Optional: Threads uses the Instagram login."),
    ("youtube", "@Daidalos_Zeus", "Optional: Google login for YouTube Studio. Never click Verify."),
]

def kc_service(platform_id, account):
    return "AGNG Posting/%s/%s" % (platform_id, account)

def keychain_present(service, account):
    if not shutil.which("security"):
        return None
    try:
        r = subprocess.run(["security", "find-generic-password", "-s", service, "-a", account],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
        return r.returncode == 0
    except Exception:
        return None

def file_present(p):
    return X(p).exists()

def chrome_profile_present():
    base = X("~/Library/Application Support/Google/Chrome")
    return base.exists() and (base / "Default").exists()

def last_post_on_host(rows, pid):
    best = None; any_row = False
    for r in rows:
        if r["platform"] == pid and r["status"] == "posted" and r["source"].startswith(HOST + ":") and "agng-claims" not in r["source"]:
            any_row = True
            dt = parse_ts(r["ts"])
            if dt is None:
                try:
                    dt = datetime.fromtimestamp(X(r["source"].split(":", 1)[1]).stat().st_mtime, timezone.utc)
                except Exception:
                    dt = None
            if dt and (best is None or dt > best):
                best = dt
    if not any_row:
        return ""
    return best.astimezone(ET).strftime("%Y-%m-%d %-I:%M %p ET") if best else "yes"

def credential_flags(rows):
    """Presence only. Values are never read."""
    out = []
    for pid, acct, why in (KEYCHAIN_SERVICES if HOST != "box" else []):
        svc = kc_service(pid, acct)
        out.append({"kind": "keychain", "host": HOST, "service": svc, "account": acct, "purpose": why,
                    "present": keychain_present(svc, acct)})
    refs = [
        ("file", "~/.codex/auth.json", "Codex CLI sign-in used by the Chrome adapters (location only)"),
        ("file", "/home/box/secrets/bluesky.env", "Bluesky app password file the box scripts read (location only)"),
    ]
    for kind, path, why in refs:
        if path.startswith("/home/box") and HOST != "box":
            continue
        if path.startswith("~/.codex") and HOST == "box":
            continue
        out.append({"kind": kind, "host": HOST, "service": path, "account": "", "purpose": why,
                    "present": file_present(path)})
    if HOST != "box":
        out.append({"kind": "chrome", "host": HOST, "service": "Google Chrome profile 'Default'", "account": "",
                    "purpose": "Signed-in browser sessions used by the Chrome adapters (cookies are never read)",
                    "present": chrome_profile_present()})
        for pid in ORDER:
            p = platform(pid)
            if p["host"] == HOST and p["adapter"] == "codex_chrome":
                out.append({"kind": "session-evidence", "host": HOST, "service": p["label"] if p["account"] in p["label"] else "%s %s" % (p["label"], p["account"]),
                            "account": p["account"],
                            "purpose": "Last verified post from this Mac's Chrome (evidence the session is signed in)",
                            "present": bool(last_post_on_host(rows, pid)), "last_post": last_post_on_host(rows, pid)})
    return out

def disk_free_gb(path="/"):
    try:
        return round(shutil.disk_usage(path).free / 1e9, 1)
    except Exception:
        return None

# ---------------------------------------------------------------- actions
def log_action(action, target="", detail=None, actor="owner"):
    row = {"id": uuid.uuid4().hex[:12], "ts": iso(), "ts_et": et_label(), "host": HOST,
           "actor": actor, "action": action, "target": target, "detail": detail or {}}
    append_jsonl(STATE / "actions_local.jsonl", row)
    return row

def merged_actions():
    rows = read_jsonl(STATE / "actions_local.jsonl") + read_jsonl(STATE / "actions.jsonl")
    for f in INBOX.glob("actions_*.jsonl"):
        rows += read_jsonl(f)
    seen = {}
    for r in rows:
        if r.get("id"):
            seen[r["id"]] = r
    return sorted(seen.values(), key=lambda r: (r.get("ts", ""), r["id"]))

# ---------------------------------------------------------------- host state + merged state
def host_state():
    rows = dedupe_rows(local_ledger())
    rh = rhizome_items()
    packs = {}
    for n in range(1, 2400):
        pk = find_vm_pack(n)
        if pk:
            packs["vm%03d" % n] = {"dir": pk["dir"], "video": pk["video"]}
    return {"app": NAME, "version": VERSION, "host": HOST, "label": H["label"], "written_at": iso(),
            "written_et": et_label(), "ledger": rows, "lanes": lanes_state(), "control": control_flags(),
            "rhizome_assets": {"rh%03d" % n: {"video": v["video"], "title": v["title"], "folder": v["folder"],
                                              "bytes": v["bytes"]} for n, v in sorted(rh.items())},
            "vm_packs": packs, "credentials": credential_flags(rows), "disk_free_gb": disk_free_gb(),
            "metrics": _metrics(),
            "dispatch": read_json(STATE / "dispatch_status.json", {}),
            "recent_results": (read_jsonl(STATE / "results.jsonl") + read_jsonl(STATE / "dryrun.jsonl"))[-40:]}

def _metrics():
    try:
        import agng_placement as P
        return P.local_metrics(H.get("app_dir", "~"))
    except Exception as e:
        return {"error": str(e)[:120]}

def write_placement(state):
    """Record where each job class should run, from live host metrics (advisory; never starts/stops lanes)."""
    try:
        import agng_placement as P
    except Exception:
        return None
    m = {h: d.get("metrics") for h, d in (state.get("hosts") or {}).items() if d.get("metrics")}
    holders = {}
    for prof, hp in (("studio-chrome", "~/tmp/vm-posts/studio_chrome.holder"),):
        if HOST == "studio":
            holders[prof] = P.holder_state(hp)
    pl = P.place(m, holders)
    write_atomic(STATE / "placement.json", json.dumps(pl, indent=1, sort_keys=True))
    key = json.dumps({k: pl[k] for k in ("render", "overflow", "backup", "api")}, sort_keys=True) + json.dumps(
        {k: (v["host"], v["runnable"]) for k, v in pl["chrome"].items()}, sort_keys=True)
    last = read_json(STATE / "placement_last.json", {})
    if last.get("key") != key:
        append_jsonl(STATE / "placement_log.jsonl", {"ts": iso(), "ts_et": et_label(), "render": pl["render"],
                     "overflow": pl["overflow"], "backup": pl["backup"], "api": pl["api"], "scores": pl["scores"],
                     "chrome": {k: v["host"] + ("" if v["runnable"] else " (busy: %s)" % (v["holder"] or v["why"])) for k, v in pl["chrome"].items()}})
        write_atomic(STATE / "placement_last.json", json.dumps({"key": key}))
    return pl

def read_json(p, default):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return default

def peer_states():
    peers = {}
    for f in INBOX.glob("host_state_*.json"):
        d = read_json(f, None)
        if d and d.get("host") and d["host"] != HOST:
            peers[d["host"]] = d
    if not IS_MASTER:
        mirror = read_json(STATE / "state.json", {})
        for h, d in (mirror.get("hosts") or {}).items():
            if h != HOST and h not in peers:
                peers[h] = d
    return peers

def build_state(local=None):
    local = local or host_state()
    hosts = {HOST: local}
    hosts.update(peer_states())
    hosts[HOST] = local
    rows = []
    for h in sorted(hosts):
        rows += hosts[h].get("ledger", [])
    rows = dedupe_rows(rows)
    uns = {("vm%03d" % int(k)): set(v) for k, v in (settings().get("vm_unskip") or {}).items()}
    rows = [r for r in rows if not (r["status"] == "skipped" and r["platform"] in uns.get(r["item"], ()))]
    idx = index_ledger(rows)
    s = settings()
    cat = catalog()
    rh_assets = {}
    vm_packs = {}
    for h in sorted(hosts):
        for k, v in hosts[h].get("rhizome_assets", {}).items():
            rh_assets.setdefault(k, {}).update({h: v})
        for k, v in hosts[h].get("vm_packs", {}).items():
            vm_packs.setdefault(k, {}).update({h: v})
    # batch 1: unique memos with at least one X or IG post
    b1 = sorted({r["item"] for r in rows if r["status"] == "posted" and r["item"].startswith("vm")
                 and r["platform"] in ("x", "instagram_pure_atheologist", "instagram_edgar.dela.cruz")})
    per_platform = {}
    for pid in ORDER:
        prow = [r for r in rows if r["platform"] == pid and r["status"] == "posted"]
        latest = sorted([r for r in prow if r.get("url") and r["item"][:2] in ("vm", "rh")],
                        key=lambda r: (r["item"][:2] == "rh", int(r["item"][2:])))[-1:]
        per_platform[pid] = {
            "posted_vm": len({r["item"] for r in prow if r["item"].startswith("vm")}),
            "posted_rh": len({r["item"] for r in prow if r["item"].startswith("rh")}),
            "latest": latest[0] if latest else None,
            "label": platform(pid)["label"], "account": platform(pid)["account"],
            "host": platform(pid)["host"], "enabled": platform(pid)["enabled"]}
    # Item table (Rhizome 100 + voice memos 1..max(cap region))
    items = []
    for n in range(1, 101):
        key = "rh%03d" % n
        a = rh_assets.get(key, {})
        title = next((v.get("title") for v in a.values() if v.get("title")), "")
        items.append({"item": key, "kind": "rhizome", "n": n, "title": title, "assets_on": sorted(a),
                      "status": {pid: cell(idx, key, pid, s) for pid in ORDER}})
    top = max([int(k[2:]) for k in vm_packs] + [int(r["item"][2:]) for r in rows if r["item"].startswith("vm")] + [120])
    for n in range(1, min(top + 30, max(cat) if cat else top) + 1):
        key = "vm%03d" % n
        c = cat.get(n, {})
        st = {pid: cell(idx, key, pid, s) for pid in ORDER}
        items.append({"item": key, "kind": "voice_memo", "n": n, "title": c.get("title", ""),
                      "duration_s": c.get("duration_s"), "date_et": c.get("date_et", ""),
                      "assets_on": sorted(vm_packs.get(key, {})), "hold": n in s["vm_holds"], "status": st})
    rh_prog = {pid: sum(1 for i in items if i["kind"] == "rhizome" and i["status"][pid]["s"] == "posted") for pid in ORDER}
    rh_need = [pid for pid in ORDER if pid != "truthsocial"]
    rh_done = {pid: sum(1 for i in items if i["kind"] == "rhizome" and (idx.get((i["item"], pid)) or {}).get("status") in ("posted", "uncertain", "skipped")) for pid in rh_need}
    rh_complete = all(v >= 100 for v in rh_done.values())
    state = {
        "app": NAME, "version": VERSION, "master": MASTER,
        "generated_by": HOST,
        "batch1": {"count": len(b1), "cap": s["vm_batch_cap"], "memos": b1[-12:],
                   "run_start": s.get("batch_start_memo"), "run_size": s.get("batch_run_size"),
                   "run_count": len([k for k in b1 if s.get("batch_start_memo") and int(k[2:]) >= int(s["batch_start_memo"])]),
                   "last_post_ts": max([r.get("ts", "") for r in rows if r["status"] == "posted" and r["item"].startswith("vm")
                                        and r["platform"] in ("x", "instagram_pure_atheologist", "instagram_edgar.dela.cruz")] or [""])},
        "rhizome": {"assets_found": len(rh_assets), "posted_per_platform": rh_prog, "done_per_platform": rh_done,
                    "complete": rh_complete, "owner": s["rhizome_owner"], "total": 100},
        "platforms": per_platform, "order": ORDER,
        "platform_config": {pid: platform(pid) for pid in ORDER},
        "settings": s, "items": items,
        "hosts": {h: {k: v for k, v in d.items()} for h, d in hosts.items()},
        "actions": merged_actions()[-300:],
        "ledger_total": len(rows),
    }
    return state

def cell(idx, key, pid, s):
    r = idx.get((key, pid))
    p = platform(pid)
    if not p["enabled"]:
        return {"s": "disabled"} if not r else {"s": r["status"], "url": r.get("url", "")}
    retry = key in (s.get("retry_failed") or {}).get(pid, [])  # owner-approved retry of a FAILED (never posted) memo
    if r and r["status"] in ("failed", "claimed") and retry:  # claimed = the app's own attempt that ended FAILED (nothing posted)
        r = None
    if r and not (pid == "bluesky" and r["status"] == "blocked"):  # a Bluesky limit hit is retried once STOP_bluesky is cleared
        return {"s": r["status"], "url": r.get("url", ""), "src": r.get("source", "")}
    if key.startswith("vm"):
        n = int(key[2:])
        if n in s["vm_holds"]:
            return {"s": "skipped", "why": "owner hold"}
        if n < int(p.get("vm_from", 1)) and n not in s.get("vm_include", []):
            return {"s": "skipped", "why": "before lane start %s" % p.get("vm_from")}
    return {"s": "queued"}

def strip_volatile(state):
    s = json.loads(json.dumps(state))
    for h in s.get("hosts", {}).values():
        h.pop("written_at", None); h.pop("written_et", None); h.pop("disk_free_gb", None); h.pop("metrics", None)
    return s

def write_state(state):
    """Master only. Rewrites state.json only when content changes, so mirrored copies stay byte-identical."""
    body = strip_volatile(state)
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    prev = read_json(STATE / "state_digest.json", {})
    hb = {"host": HOST, "heartbeat": iso(), "heartbeat_et": et_label()}
    write_atomic(STATE / "heartbeat.json", json.dumps(hb))
    if prev.get("digest") == digest and (STATE / "state.json").exists():
        return False
    state["generated_at"] = iso(); state["generated_et"] = et_label(); state["content_digest"] = digest
    write_atomic(STATE / "state.json", json.dumps(state, ensure_ascii=False, sort_keys=True, indent=1))
    write_atomic(STATE / "actions.jsonl", "".join(json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n" for a in merged_actions()))
    write_atomic(STATE / "state_digest.json", json.dumps({"digest": digest, "at": iso()}))
    return True

def export_outbox():
    """Non-master hosts: write host_state_<host>.json + actions_<host>.jsonl for the agent to carry to the master."""
    hs = host_state()
    write_atomic(OUTBOX / ("host_state_%s.json" % HOST), json.dumps(hs, ensure_ascii=False, sort_keys=True))
    write_atomic(OUTBOX / ("actions_%s.jsonl" % HOST), "".join(
        json.dumps(a, ensure_ascii=False, sort_keys=True) + "\n" for a in read_jsonl(STATE / "actions_local.jsonl")))
    return [str(OUTBOX / ("host_state_%s.json" % HOST)), str(OUTBOX / ("actions_%s.jsonl" % HOST))]

def collect_once():
    st = build_state()
    write_placement(st)
    if IS_MASTER:
        changed = write_state(st)
    else:
        export_outbox(); changed = False
    return st, changed
