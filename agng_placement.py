"""AGNG Posting: four-host placement scheduler.

Reads each host's live free RAM, free disk and load (from this host directly, and from the
peer host_state files the mirror carries) and places job classes on hosts:

  render   heavy ffmpeg render/encode, pack building, OCR id-scan  -> Studio first
  chrome   Codex CLI Chrome posting (X, FB, IGs, Threads, Truth, YouTube) -> Studio + Mini,
           ONE lane per Chrome profile, guarded by a holder lock per browser
  api      light scripting and API posting (Bluesky), mirror/sync -> box
  overflow backup copies, spill-over light jobs -> Air (never unlocks its screen; never Chrome)

Hard rules (from Edgar's SOP):
  * Mini keeps >= 5 GB free disk; nothing that writes media is placed there below the floor.
  * Never two lanes on the same Chrome profile (one holder per browser).
  * Air: overflow/backup only, background shell only, no GUI/Chrome, and its screen stays locked.
This module only DECIDES and RECORDS; it never starts, stops or restarts a lane by itself.
"""
import json, os, platform, shutil, subprocess, time
from pathlib import Path

HOSTS = {
    "studio": {"ram_gb": 94, "roles": ["render", "chrome", "api", "overflow"], "chrome_profiles": ["studio-chrome"], "disk_floor_gb": 20},
    "mini":   {"ram_gb": 16, "roles": ["chrome", "render-light", "api"], "chrome_profiles": ["mini-chrome"], "disk_floor_gb": 5},
    "box":    {"ram_gb": None, "roles": ["api", "render-light", "sync", "idscan"], "chrome_profiles": [], "disk_floor_gb": 5, "ocr": True},
    "air":    {"ram_gb": 8, "roles": ["overflow", "backup"], "chrome_profiles": [], "disk_floor_gb": 3, "gui": False},
}
# Chrome lanes and the profile each must own exclusively.
CHROME_LANES = {
    "x": "mini-chrome", "instagram_pure_atheologist": "mini-chrome", "threads": "mini-chrome",
    # 8:02 AM ET: FB and Truth moved to the Mini Chrome (shared via mini_chrome.holder)
    "facebook": "mini-chrome", "truthsocial": "mini-chrome", "instagram_edgar.dela.cruz": "studio-chrome",
    "youtube": "studio-chrome",
}
API_LANES = {"bluesky": "box"}
PREF = {"idscan": ["box"],  # only the box has pytesseract; Macs reuse its CLEAN/HOLD results (held/scan-results)
        "render": ["studio", "mini", "box"], "api": ["box", "studio", "mini"],
        "overflow": ["air", "box"], "backup": ["air", "box", "studio"]}

def _sh(cmd):
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=8).stdout
    except Exception:
        return ""

def local_metrics(path="~"):
    """Free RAM (GB), free disk (GB) and 1-min load for THIS host. Read-only."""
    p = os.path.expanduser(path)
    du = shutil.disk_usage(p if os.path.exists(p) else "/")
    m = {"ts": time.time(), "disk_free_gb": round(du.free / 1e9, 1), "load1": round(os.getloadavg()[0], 2),
         "cpus": os.cpu_count() or 1}
    if platform.system() == "Darwin":
        total = int(_sh(["sysctl", "-n", "hw.memsize"]) or 0)
        vs = _sh(["vm_stat"]); pg = 16384
        if "page size of" in vs:
            try: pg = int(vs.split("page size of")[1].split()[0])
            except Exception: pass
        free = 0
        for line in vs.splitlines():
            if line.startswith(("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable")):
                free += int(line.split(":")[1].strip().rstrip("."))
        m.update(ram_total_gb=round(total / 1e9, 1), ram_free_gb=round(free * pg / 1e9, 1))
    else:
        info = {}
        try:
            for line in open("/proc/meminfo"):
                k, v = line.split(":"); info[k] = int(v.split()[0]) * 1024
        except Exception:
            pass
        m.update(ram_total_gb=round(info.get("MemTotal", 0) / 1e9, 1), ram_free_gb=round(info.get("MemAvailable", 0) / 1e9, 1))
    return m

def headroom(h, m):
    """0..1 score: free RAM share, CPU load share and disk above floor."""
    if not m:
        return 0.0
    floor = HOSTS[h]["disk_floor_gb"]
    if m.get("disk_free_gb", 0) < floor:
        return 0.0
    ram = min(1.0, (m.get("ram_free_gb") or 0) / max(1.0, (m.get("ram_total_gb") or 1)))
    cpu = max(0.0, 1 - (m.get("load1", 0) / max(1, m.get("cpus", 1))))
    disk = min(1.0, (m["disk_free_gb"] - floor) / 50.0)
    return round(0.45 * ram + 0.35 * cpu + 0.20 * disk, 3)

def place(metrics, holders=None):
    """metrics: {host: local_metrics()} ; holders: {chrome_profile: lane holding it or ''}.
    Returns {"chrome": {platform: {...}}, "api": {...}, "render": host, "overflow": host, "notes": [...]}."""
    holders = holders or {}
    out = {"ts": time.time(), "chrome": {}, "api": {}, "notes": [], "scores": {}}
    for h in HOSTS:
        out["scores"][h] = headroom(h, metrics.get(h))
    mini = metrics.get("mini") or {}
    if mini and mini.get("disk_free_gb", 99) < 5:
        out["notes"].append("Mini below its 5 GB disk floor (%.1f GB): no media-writing jobs there" % mini["disk_free_gb"])
    for job in ("render", "idscan", "overflow", "backup"):
        cands = [h for h in PREF[job] if out["scores"].get(h, 0) > 0.05 or (job == "backup" and metrics.get(h))]
        out[job] = cands[0] if cands else None
    for pid, prof in CHROME_LANES.items():
        host = prof.split("-")[0]
        ok = out["scores"].get(host, 0) > 0.0
        out["chrome"][pid] = {"host": host, "profile": prof, "holder": holders.get(prof, ""),
                              "runnable": ok and not holders.get(prof),
                              "why": "" if ok else "%s has no headroom / below disk floor" % host}
    for pid, host in API_LANES.items():
        alt = host if out["scores"].get(host, 0) > 0.05 else next((h for h in PREF["api"] if out["scores"].get(h, 0) > 0.05), host)
        out["api"][pid] = {"host": alt, "preferred": host}
    out["notes"].append("One Chrome lane per profile: studio-chrome and mini-chrome each run one job at a time (holder lock).")
    out["notes"].append("Air is overflow/backup only (background shell, screen stays locked, no Chrome).")
    return out

def holder_state(path):
    p = Path(os.path.expanduser(path))
    return p.read_text().split()[0] if p.exists() and p.read_text().strip() else ""

if __name__ == "__main__":
    import sys
    m = {"local": local_metrics()}
    print(json.dumps(m, indent=1))
