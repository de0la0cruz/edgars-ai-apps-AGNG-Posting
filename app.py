#!/usr/bin/env python3
"""AGNG Posting — local posting app. Run: python3 app.py   (serves http://127.0.0.1:<port>/)
Options: --collect-once | --export | --dryrun PLATFORM [ITEM ...] | --port N"""
import json, os, subprocess, sys, threading, time, mimetypes
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
import agng_core as C
import agng_dispatch as D

STATIC = C.APP / "static"; DOCS = C.APP / "docs"
CACHE = {"t": 0, "state": None}
CLOCK = threading.Lock()

def cached_state(force=False):
    with CLOCK:
        if force or not CACHE["state"] or time.time() - CACHE["t"] > 8:
            CACHE["state"] = C.build_state(); CACHE["t"] = time.time()
        return CACHE["state"]

def view_state():
    st = dict(cached_state())
    st["this_host"] = C.HOST; st["is_master"] = C.IS_MASTER
    st["control"] = C.control_flags(); st["sched"] = D.sched_state()
    st["dispatch_status"] = C.read_json(C.STATE / "dispatch_status.json", {})
    st["mirror"] = mirror_info()
    st["gates"] = {pid: (D.schedule_gate(pid) or "") for pid in C.ORDER}
    return st

def mirror_info():
    out = {}
    for name in ("state.json", "actions.jsonl"):
        p = C.STATE / name
        out[name] = {"sha256": C.sha256_file(p) if p.exists() else "", "mtime": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime)) if p.exists() else ""}
    out["heartbeat"] = C.read_json(C.STATE / "heartbeat.json", {})
    out["inbox"] = sorted(x.name for x in C.INBOX.iterdir())
    out["log"] = C.read_jsonl(C.STATE / "mirror_log.jsonl")[-10:]
    return out

def keychain_set(platform_id, account, secret):
    """Stores straight into the macOS login Keychain via `security -i` on stdin (value never in argv, logs, or files)."""
    if sys.platform != "darwin":
        return False, "Keychain is only available on the Macs"
    svc = C.kc_service(platform_id, account)
    q = lambda s: '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'
    cmd = "add-generic-password -U -s %s -a %s -l %s -w %s\n" % (q(svc), q(account), q(svc), q(secret))
    r = subprocess.run(["security", "-i"], input=cmd, text=True, capture_output=True, timeout=20)
    cmd = None; secret = None
    ok = C.keychain_present(svc, account)
    return bool(ok), "stored" if ok else "Keychain refused the item"

def keychain_delete(platform_id, account):
    svc = C.kc_service(platform_id, account)
    r = subprocess.run(["security", "delete-generic-password", "-s", svc, "-a", account], capture_output=True, timeout=20)
    return r.returncode == 0

def lane_dirs():
    lanes = dict(C.H.get("lanes", {}))
    t = os.environ.get("AGNG_TEST_LANE")
    if t:
        lanes["TEST-DUMMY"] = {"dir": t, "pidfile": "driver.pid", "platforms": []}
    return lanes

def control(body):
    a = body.get("action"); tgt = body.get("target", "")
    if not body.get("confirm"):
        return 400, {"error": "confirmation required"}
    f = C.CONTROL
    if a == "dispatch_on":
        (f / "DISPATCH_ON").write_text(C.iso())
    elif a == "dispatch_off":
        (f / "DISPATCH_ON").exists() and (f / "DISPATCH_ON").unlink()
    elif a == "live_on":
        (f / "LIVE").write_text(C.iso())
    elif a == "live_off":
        (f / "LIVE").exists() and (f / "LIVE").unlink()
    elif a == "stop_platform":
        (f / ("STOP_" + tgt)).write_text("owner STOP %s\n" % C.iso())
    elif a == "resume_platform":
        p = f / ("STOP_" + tgt); p.exists() and p.unlink()
    elif a == "clear_break":
        ss = D.sched_state(); ss.setdefault(tgt, {}).pop("break_until", None); D.save_sched(ss)
    elif a in ("lane_stop", "lane_clear"):
        ln = lane_dirs().get(tgt)
        if not ln:
            return 400, {"error": "lane %s is not on this Mac" % tgt}
        stop = C.X(ln["dir"]) / "STOP"
        if a == "lane_stop":
            stop.write_text("AGNG Posting owner STOP %s (%s)\n" % (C.et_label(), body.get("note", "")))
        elif stop.exists():
            stop.rename(stop.with_name("STOP.cleared-agng-%s" % time.strftime("%Y%m%dT%H%M%S")))
    elif a == "settings":
        C.save_settings(body.get("settings", {}))
    elif a == "platform_override":
        ov = C.plat_overrides(); allowed = {"enabled", "min_interval_min", "vm_from"}
        ov.setdefault(tgt, {}).update({k: v for k, v in body.get("values", {}).items() if k in allowed})
        if tgt == "truthsocial":
            ov[tgt]["enabled"] = False
        C.write_atomic(C.STATE / "platform_overrides.json", json.dumps(ov, indent=1))
    elif a == "onboarded":
        (C.STATE / "ONBOARDED").write_text(C.iso())
    elif a == "note":
        pass
    else:
        return 400, {"error": "unknown action"}
    row = C.log_action(a, tgt, {k: v for k, v in body.items() if k not in ("confirm", "secret", "password")})
    cached_state(force=True)
    return 200, {"ok": True, "action": row}

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def send(self, code, obj, ctype="application/json"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(data)))
        self.end_headers(); self.wfile.write(data)
    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")
    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            return self.send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if path.startswith("/static/"):
            p = (STATIC / path[8:]).resolve()
            if STATIC in p.parents and p.exists():
                return self.send(200, p.read_bytes(), (mimetypes.guess_type(str(p))[0] or "text/plain") + "; charset=utf-8")
        if path == "/api/state":
            return self.send(200, view_state())
        if path == "/api/docs":
            return self.send(200, sorted(str(p.relative_to(DOCS)) for p in DOCS.rglob("*.md")) + sorted(str(p.relative_to(DOCS)) for p in DOCS.rglob("*.txt")))
        if path.startswith("/api/doc/"):
            p = (DOCS / path[9:]).resolve()
            if DOCS in p.parents and p.exists():
                return self.send(200, p.read_bytes(), "text/plain; charset=utf-8")
        if path.startswith("/api/run/"):
            p = (C.RUNS / path[9:]).resolve()
            if C.RUNS in p.parents and p.exists() and p.is_file():
                return self.send(200, p.read_bytes(), "text/plain; charset=utf-8")
        self.send(404, {"error": "not found"})
    def do_POST(self):
        if self.headers.get("Origin") and not self.headers["Origin"].startswith(("http://127.0.0.1", "http://localhost")):
            return self.send(403, {"error": "local only"})
        path = self.path.split("?")[0]
        try:
            b = self.body()
        except Exception:
            return self.send(400, {"error": "bad json"})
        if path == "/api/control":
            code, out = control(b); return self.send(code, out)
        if path == "/api/dryrun":
            pid = b.get("platform")
            if C.platform(pid)["host"] != C.HOST:
                return self.send(400, {"error": "%s runs on the %s; open AGNG Posting there" % (pid, C.platform(pid)["host"])})
            out = D.dry_run(pid, b.get("items") or None, int(b.get("count") or 2)); cached_state(force=True)
            return self.send(200, {"ok": True, "results": out})
        if path == "/api/credential":
            if not b.get("confirm"):
                return self.send(400, {"error": "confirmation required"})
            pid, acct = b.get("platform", ""), b.get("account", "")
            if b.get("delete"):
                ok = keychain_delete(pid, acct); C.log_action("credential_delete", C.kc_service(pid, acct), {"ok": ok})
                cached_state(force=True); return self.send(200, {"ok": ok})
            secret = b.pop("secret", "")
            if not secret:
                return self.send(400, {"error": "empty"})
            ok, msg = keychain_set(pid, acct, secret); secret = None
            C.log_action("credential_store", C.kc_service(pid, acct), {"ok": ok})
            cached_state(force=True)
            return self.send(200, {"ok": ok, "msg": msg})
        self.send(404, {"error": "not found"})

def collector(stop):
    while not stop.is_set():
        try:
            C.collect_once(); cached_state(force=True)
        except Exception as e:
            C.append_jsonl(C.STATE / "errors.jsonl", {"ts": C.iso(), "where": "collector", "err": str(e)[:300]})
        stop.wait(60)

def main():
    a = sys.argv[1:]
    if "--collect-once" in a:
        st, ch = C.collect_once(); print(json.dumps({"host": C.HOST, "changed": ch, "batch1": st["batch1"], "ledger": st["ledger_total"]})); return
    if "--export" in a:
        print("\n".join(C.export_outbox())); return
    if "--dryrun" in a:
        i = a.index("--dryrun"); pid = a[i + 1]; items = [x for x in a[i + 2:] if not x.startswith("--")]
        for r in D.dry_run(pid, items or None):
            print(json.dumps(r, ensure_ascii=False))
        return
    port = int(a[a.index("--port") + 1]) if "--port" in a else C.H["port"]
    stop = threading.Event()
    if sys.platform == "darwin" and C.settings().get("keep_awake", True):
        # Keep display + system awake while the app runs (display sleep at 10 min + 5-min screen-lock delay locked the
        # Mini mid-run on Nov 26). -w ties it to this process: it ends the moment the app exits. No system setting changes.
        try:
            import subprocess
            subprocess.Popen(["/usr/bin/caffeinate", "-dimsu", "-w", str(os.getpid())],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            print("caffeinate not started: %s" % e, flush=True)
    threading.Thread(target=collector, args=(stop,), daemon=True).start()
    threading.Thread(target=D.loop, args=(stop,), daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print("AGNG Posting on http://127.0.0.1:%d/ (host=%s)" % (port, C.HOST), flush=True)
    try:
        srv.serve_forever()
    finally:
        stop.set()

if __name__ == "__main__":
    main()
