#!/usr/bin/env python3
"""AGNG Posting adapters + dispatcher. Dispatch is OFF unless state/control/DISPATCH_ON exists.
Real posting additionally needs state/control/LIVE; without it every dispatch is a dry run.
Adapters wrap the existing mechanisms (Codex CLI Chrome runs as in mkrun.sh; Bluesky XRPC as in
post_three.py) without touching the running drivers."""
import json, os, re, shutil, subprocess, sys, tarfile, threading, time, urllib.parse, urllib.request
from datetime import timedelta
from pathlib import Path
import agng_core as C

LOCK = threading.Lock()
CHROME_BUSY = {"job": None}
WARN_RE = re.compile(r"rate limit|try again later|spam|temporarily blocked|going too fast|daily upload limit|"
                     r"upload limit|verify (it'?s|that it'?s) you|suspicious|restricted|action blocked|checkpoint|please wait a moment|too fast", re.I)

# ------------------------------------------------------------------ job preparation
def item_texts(item):
    """Verbatim caption variants for an item on this host, or (None, reason)."""
    s = C.settings()
    if item.startswith("rh"):
        n = int(item[2:])
        a = C.rhizome_items().get(n)
        if not a:
            return None, "Rhizome %03d files are not on this Mac (looked in %s)" % (n, ", ".join(C.H.get("rhizome", [])))
        full = Path(a["caption"]).read_text(encoding="utf-8", errors="replace").strip() if a["caption"] else ""
        title = "AGNG Rhizome %03d/100 — %s" % (n, a["title"]) if a["title"] else "AGNG Rhizome %03d/100" % n
        t = {"video": a["video"], "full": full, "x": full, "ig": C.cut_et_cetera(full, s["ig_caption_max"]),
             "threads": C.split_parts(full, s["threads_part_max"]), "bsky": C.split_parts(full, s["bsky_part_max"], number=False),
             "yt_title": title[:100], "yt_desc": full, "fetch_url": "",
             "src": a.get("pack") or a["caption"], "title": a["title"]}
        d = Path(a["pack"]) if a.get("pack") else None
        if d:
            rd = lambda f: (d / f).read_text(encoding="utf-8", errors="replace").strip() if (d / f).exists() else ""
            t["full"] = rd("fb.txt") or full; t["x"] = rd("x.txt") or t["full"]; t["ig"] = rd("ig.txt") or t["ig"]
            parts = [(d / f).read_text(encoding="utf-8", errors="replace").strip() for f in sorted(os.listdir(d)) if re.fullmatch(r"part\d+\.txt", f)]
            if parts:
                t["threads"] = parts
            if (d / "bsky_thread.json").exists():
                try:
                    t["bsky"] = [str(x) for x in json.loads((d / "bsky_thread.json").read_text())]
                except Exception:
                    pass
            t["yt_title"] = (rd("youtube_title.txt") or t["yt_title"])[:100]
            t["yt_desc"] = rd("youtube_description.txt") or t["yt_desc"]
        return t, ""
    t, why = _vm_texts(item, s)
    co = (s.get("caption_overrides") or {}).get(str(int(item[2:])))
    if t and co:
        co = co.strip()
        t.update({"full": co, "x": co, "ig": co, "threads": [co], "bsky": [co], "yt_desc": co, "caption_override": True})
    return t, why

def _vm_texts(item, s):
    n = int(item[2:])
    cat = C.catalog().get(n, {})
    pk = C.find_vm_pack(n)
    url = "" if pk else C.vm_queue_url(n)
    if not pk and not url:
        return None, "No pack for memo %03d on this Mac (looked in %s)" % (n, ", ".join(C.H.get("packs", [])))
    if not pk:
        return {"video": "", "fetch_url": url, "full": "", "x": "", "ig": "", "threads": [], "bsky": [],
                "yt_title": cat.get("title", "")[:100], "yt_desc": "", "src": url, "title": cat.get("title", "")}, ""
    d = Path(pk["dir"])
    rd = lambda f: (d / f).read_text(encoding="utf-8", errors="replace").strip() if (d / f).exists() else ""
    full = rd("fb.txt") or rd("x.txt") or rd("ig.txt")
    bsky_src = rd("x.txt") or rd("caption.txt") or rd("ig.txt") or rd("fb.txt") or full
    parts = [ (d / f).read_text(encoding="utf-8", errors="replace").strip() for f in sorted(pk["files"]) if re.fullmatch(r"part\d+\.txt", f)]
    return {"video": pk["video"], "fetch_url": "", "full": full, "x": rd("x.txt") or full,
            "ig": rd("ig.txt") or C.cut_et_cetera(full, s["ig_caption_max"]),
            "threads": parts or C.split_parts(full, s["threads_part_max"]),
            "bsky": C.split_parts(bsky_src, s["bsky_part_max"], number=False), "yt_title": (cat.get("title") or "Voice memo %03d" % n)[:100],
            "yt_desc": full, "src": pk["dir"], "title": cat.get("title", "")}, ""

def owner_note(item, pid):
    st = C.settings(); n = str(int(item[2:])) if item.startswith("vm") else ""
    out = ""
    if n and pid in (st.get("vm_unskip") or {}).get(n, []):
        out += ("\n\nOWNER DECISION: an earlier run skipped this memo because of its wording. Edgar (the account owner and author) "
                "reviewed that and decided on 2026-11-25 9:40 PM ET to post it verbatim on this platform. If the platform itself "
                "warns or blocks, stop and log RATE_LIMITED with the exact text as usual.")
    if n and (st.get("caption_overrides") or {}).get(n):
        out += "\n\nCAPTION: Edgar chose the caption for this memo; the caption files already contain it. Use them as-is."
    return out

HEADER = ("You control Google Chrome on this Mac (exclusive control). Do not ask questions. Work steadily. "
          "This run is {label} only. Do not post to any other platform. Do not sign in to any account, do not type a password, "
          "code, or credential, and do not switch accounts. If {label} is not already signed in as {account}, log FAILED with note "
          "\"not signed in as {account}\" and stop.\n\nAppend one JSON line to {results}:\n"
          "{{\"platform\":\"{pid}\",\"account\":\"{account}\",\"item\":\"{item}\",\"status\":\"POSTED|FAILED|SKIPPED|UNCERTAIN|RATE_LIMITED\","
          "\"permalink\":\"\",\"video_plays\":true,\"note\":\"\"}}\n\n"
          "FILE PICKER: Cmd+Shift+G, Cmd+A, TYPE the path {video}, Return, Open.\n"
          "TEXT: run pbcopy < FILE in the shell, then Cmd+V in the text box. Never edit text; no hashtags added.\n"
          "Before posting, glance at the account's latest posts; if this item is already there, log SKIPPED (duplicate) and stop. "
          "Stop entirely on any rate limit / \"try again later\" / spam / block / verification warning and log RATE_LIMITED with the exact text.\n\n")

BODY = {
 "x": "X {account}: ONE single long post (video + the text in {f_x}). Wait until the upload says ready, then Post. Open the post, play it, confirm time advances, and record the permalink.",
 "facebook": "Facebook \"AntiGod NotGod\" (Chrome is signed in as the page or profile named \"AntiGod NotGod\"; either one is correct and counts as signed in as AntiGod NotGod; do not switch Facebook accounts or pages): ONE single post — the video plus the full unchanged text in {f_full}. Post it as a Reel when the composer accepts the full uncut video; if Reels rejects it as too long, post a regular page video. Never trim the video. Wait until upload is ready, Post, open the post, play it, confirm time advances, record the permalink.",
 "instagram_pure_atheologist": "FIRST, before anything else: open https://www.instagram.com/pure_atheologist/ and confirm the page shows an \"Edit profile\" button (that proves this Chrome is signed in as @pure_atheologist). If it does not, log FAILED with note \"not signed in as @pure_atheologist\" and stop without posting. Instagram {account} (already signed in; never switch accounts; if signed out, stop — the owner signs in with Continue with Facebook): reel with the text in {f_ig}, original crop, Facebook cross-share off. The in-browser preview may say \"Unable to play media\"; ignore that and share. Open the reel and record the permalink.",
 "instagram_edgar.dela.cruz": "FIRST, before anything else: open https://www.instagram.com/edgar.dela.cruz/ and confirm the page shows an \"Edit profile\" button (that proves this Chrome is signed in as @edgar.dela.cruz). If it does not, log FAILED with note \"not signed in as @edgar.dela.cruz\" and stop without posting. Instagram {account} (already signed in; never switch accounts; if signed out, stop — the owner signs in with Continue with Facebook): reel with the text in {f_ig}, original crop, Facebook cross-share off. The in-browser preview may say \"Unable to play media\"; ignore that and share. Open the reel and record the permalink. Then open https://www.instagram.com/edgar.dela.cruz/ and log POSTED only if the new reel is visible there (if the profile shown is not @edgar.dela.cruz, log FAILED \"wrong account\"). Leave any GitHub window untouched.",
 "threads_text": "Threads {account}: TEXT-ONLY thread (this memo's video is over 5:00, so no video is attached; Edgar's rule is that Threads never skips a memo). First post: the text in {f_t1}; for each further part file ({f_tparts}) use \"Add to thread\" in order; then Post. Record the first post's permalink. Do not use the file picker.",
 "truthsocial": "Truth Social {account}: ONE post only. Video plus the text in {f_truth}, verbatim (it is the memo's part01 caption and may already end with an et cetera cut; do not restore cut text). Do NOT reply, thread, or post part 2 even if other part files exist. If the compose box will not take the caption, post only a caption file you rewrote that ends with the exact words \"et cetera\" at a clean word boundary. Wait until the upload is ready, Post, open the post, play it until time advances, and log POSTED only with a working permalink. Stop on rate limit, \"You're going too fast\", \"Please wait a moment and try again\", \"try again later\", spam or block, and log RATE_LIMITED with the exact text.",
 "threads": "Threads {account}: new thread; video on the first post with {f_t1}; for each further part file ({f_tparts}) use \"Add to thread\" in order; then Post. Record the first post's permalink.",
 "youtube": "YouTube channel {account} (channel id {channel}) in YouTube Studio (studio.youtube.com) — Create > Upload video. Title: the text in {f_yt_title}. Description: the text in {f_yt_desc}, verbatim; if it does not fit, log FAILED and stop (never shorten it or add \"et cetera\"). The video is 1080p: upload the file as is, do not trim or transcode. Audience: No, it's not made for kids. Visibility: Public. NEVER click Verify or any phone/identity verification button; if YouTube asks for verification or shows a daily upload limit, log RATE_LIMITED with the text and stop. Wait for processing to start, record the video URL (youtu.be/... or youtube.com/shorts/...).",
}

def write_texts(run, t):
    files = {}
    def w(name, text):
        p = run / name; p.write_text(text + "\n", encoding="utf-8"); files[name] = str(p); return str(p)
    w("full.txt", t["full"]); w("x.txt", t["x"]); w("ig.txt", t["ig"])
    for i, p in enumerate(t["threads"], 1):
        w("threads_part%02d.txt" % i, p)
    for i, p in enumerate(t["bsky"], 1):
        w("bsky_part%02d.txt" % i, p)
    w("yt_title.txt", t["yt_title"]); w("yt_desc.txt", t["yt_desc"])
    w("truth.txt", t.get("truth") or C.cut_et_cetera(t["full"], C.settings().get("truth_caption_max", 500)))
    return files

def codex_cmd(run):
    exe = str(C.X(C.H.get("codex", "~/.local/bin/codex")))
    return [exe, "exec", "--skip-git-repo-check", "--sandbox", "danger-full-access",
            "--dangerously-bypass-approvals-and-sandbox", "--enable", "computer_use", "--enable", "browser_use",
            "-C", str(run), "--json", "-o", str(run / "last.txt"), "-"]

def prepare(item, pid, dry=True):
    p = C.platform(pid)
    rid = "%s-%s-%s" % (time.strftime("%Y%m%dT%H%M%S"), item, pid.replace(".", "_"))
    run = C.RUNS / rid
    t, why = item_texts(item)
    job = {"run_id": rid, "item": item, "platform": pid, "label": p["label"], "account": p["account"],
           "adapter": p["adapter"], "host": C.HOST, "dry": dry, "blockers": [], "notes": []}
    if t is None:
        job["blockers"].append(why); return job
    run.mkdir(parents=True, exist_ok=True)
    job["run_dir"] = str(run)
    if t["fetch_url"]:
        floor = C.H.get("disk_floor_gb", 5); free = C.disk_free_gb()
        job["notes"].append("pack not on disk; would fetch %s into %s (disk free %s GB, floor %s GB)" % (t["fetch_url"], run, free, floor))
        if free is not None and free < floor + 1:
            job["blockers"].append("disk free %s GB is too close to the %s GB floor" % (free, floor))
        if dry:
            job["video"] = "(fetched at dispatch)"
            (run / "fetch_url.txt").write_text(t["fetch_url"])
            return finish_prep(job, run, p, t, pid)
        t = fetch_pack(item, t["fetch_url"], run)
        if t is None:
            job["blockers"].append("fetch failed"); return job
    job["video"] = t["video"]
    if not t["video"] or not os.path.exists(t["video"]):
        job["blockers"].append("video file missing: %s" % t["video"])
    dur = C.ffprobe_duration(t["video"]) if t["video"] else None
    job["duration_s"] = dur
    src = Path(t["src"]) if t.get("src") and os.path.isdir(str(t.get("src"))) else None
    if pid == "threads" and src and (src / "LENGTH_FLAGS.txt").is_file() and "Threads 5:00" in (src / "LENGTH_FLAGS.txt").read_text(errors="replace"):
        dur = max(dur or 0, 301)
    if pid == "threads" and dur and dur > p.get("max_video_s", 300):
        # t3566u: Threads never skips a memo; over 5:00 the caption goes out as a text-only thread.
        job["text_only"] = True
        job["notes"].append("Threads text-only thread (video %.0f s > 5:00)" % dur)
    if pid == "truthsocial" and item.startswith("vm"):
        pp = item[2:]
        # Truth's caption is the lane's own 500-char part-1 et cetera cut (codex-truth/batch/posNNN/part01.txt),
        # made by the lane's stage_pack.sh; never a Threads part01 from the memo pack.
        cands = [C.X(b) / ("pos" + pp) / "part01.txt" for b in C.H.get("truth_packs", [])]
        p1 = next((c for c in cands if c.is_file()), None)
        if not p1 and not dry and C.H.get("truth_stage") and C.X(C.H["truth_stage"]).is_file():
            try:
                subprocess.run(["/bin/bash", str(C.X(C.H["truth_stage"])), str(int(pp))], capture_output=True, text=True, timeout=900)
            except Exception:
                pass
            p1 = next((c for c in cands if c.is_file()), None)
        if p1 and not t.get("caption_override"):
            t["truth"] = p1.read_text(encoding="utf-8", errors="replace").strip()
        elif not t.get("caption_override"):
            job["blockers"].append("WAIT: Truth part01.txt for memo %s is not on this Mac yet" % pp)
    if t.get("video") and os.path.exists(t["video"]) and item.startswith("vm"):
        rc, why = id_scan(item, t["video"], run, dry)
        if rc == 2:
            job["blockers"].append("HOLD_ID_SCAN: %s (memo held; number never logged)" % why); job["held"] = True
        elif rc not in (0, None):
            # Macs have no OCR module; the box runs the scans and ships CLEAN/HOLD files into scan_dir. Wait, don't post.
            job["blockers"].append("WAIT: ID scan result for memo %s not ready (%s); the box runs scans" % (item[2:], why))
        elif rc is None:
            job["notes"].append("would run the pre-post ID scan before posting")
    return finish_prep(job, run, p, t, pid)

def id_scan(item, video, run, dry):
    """Pre-post visual ID scan (SSN / ITIN / card patterns). 0 clean, 2 hold, 1 error, None skipped in dry run."""
    pp = item[2:]
    for hf in C.H.get("held_files", []):
        f = C.X(hf)
        if f.exists() and (pp in f.read_text().split() or str(int(pp)) in f.read_text().split()):
            return 2, "HOLD memo=%s class=prelisted" % pp
    sd = C.X(C.H["scan_dir"]) if C.H.get("scan_dir") else run
    out = sd / ("%s.txt" % pp)
    if out.exists() and out.read_text().strip():
        last = [l for l in out.read_text().splitlines() if l.startswith(("CLEAN memo=", "HOLD memo="))][-1:]
        if last:
            return (2 if last[0].startswith("HOLD") else 0), last[0][:120]
    if dry:
        return None, ""
    hook = C.APP / "hooks" / "prepost_id_scan_fast.py"
    if not hook.exists():
        return 1, "scan hook missing"
    sd.mkdir(parents=True, exist_ok=True)
    try:
        r = subprocess.run([sys.executable, str(hook), "--fps", "0.5", "--video", video, "--memo", item[2:], "--out", str(out)],
                           capture_output=True, text=True, timeout=900, env=dict(os.environ, PATH="/opt/homebrew/bin:/usr/local/bin:" + os.environ.get("PATH", "")))
    except Exception as e:
        return 1, str(e)[:80]
    first = out.read_text().splitlines()[0] if out.exists() and out.read_text().strip() else ""
    if r.returncode == 2:
        for hf in C.H.get("held_files", [])[:1]:
            with open(C.X(hf), "a") as fh:
                fh.write(pp + "\n")
        C.append_jsonl(C.STATE / "held_ids.jsonl", {"item": item, "ts": C.iso(), "class": first.split()[2] if len(first.split()) > 2 else "id"})
    return r.returncode, first[:120]

def finish_prep(job, run, p, t, pid):
    files = write_texts(run, t)
    job["texts"] = {k: os.path.basename(v) for k, v in files.items()}
    job["parts"] = {"threads": len(t["threads"]), "bsky": len(t["bsky"])}
    job["source"] = t["src"]
    res = run / "results.jsonl"
    if p["adapter"] == "codex_chrome":
        tparts = [files[k] for k in sorted(files) if k.startswith("threads_part")]
        bkey = "threads_text" if (pid == "threads" and job.get("text_only")) else pid
        body = BODY[bkey].format(account=p["account"], channel=p.get("channel_id", ""), f_x=files["x.txt"],
                                f_full=files["full.txt"], f_ig=files["ig.txt"], f_t1=tparts[0] if tparts else "",
                                f_tparts=", ".join(tparts[1:]) or "none", f_yt_title=files["yt_title.txt"],
                                f_yt_desc=files["yt_desc.txt"], f_truth=files.get("truth.txt", files["full.txt"]))
        hdr = HEADER
        if job.get("text_only"):
            hdr = hdr.replace("FILE PICKER: Cmd+Shift+G, Cmd+A, TYPE the path {video}, Return, Open.\n", "NO VIDEO: this is a text-only thread; do not attach any file.\n")
        prompt = hdr.format(label=p["label"], account=p["account"], results=res, pid=pid, item=job["item"],
                               video=job.get("video", "")) + body + owner_note(job["item"], pid) + "\n\nFinish on about:blank and print a one-line summary.\n"
        (run / "prompt.txt").write_text(prompt, encoding="utf-8")
        cmd = codex_cmd(run)
        (run / "cmd.txt").write_text(" ".join(cmd) + " < prompt.txt\n")
        job["cmd"] = cmd
        if not C.X(C.H.get("codex", "~/.local/bin/codex")).exists():
            job["blockers"].append("Codex CLI not found at %s" % C.H.get("codex"))
    elif p["adapter"] == "bsky_api":
        job["cmd"] = ["(in-process) Bluesky XRPC: createSession -> getUploadLimits -> uploadVideo -> createRecord x%d" % len(t["bsky"])]
        (run / "cmd.txt").write_text(job["cmd"][0] + "\n")
        kc = C.keychain_present(C.kc_service("bluesky", p["account"]), p["account"])
        job["notes"].append("Keychain app password: %s" % ("present" if kc else "missing"))
        if not kc:
            job["blockers"].append("Bluesky app password missing in Keychain (Credentials screen)")
        if job.get("video") and os.path.exists(job["video"]) and os.path.getsize(job["video"]) >= 100_000_000:
            job["blockers"].append("video over Bluesky 100 MB limit")
    else:
        job["blockers"].append("platform has no adapter (disabled)")
    (run / "job.json").write_text(json.dumps(job, indent=1, ensure_ascii=False))
    return job

def fetch_pack(item, url, run):
    n = int(item[2:]); pp = "%03d" % n
    cache = C.X(C.H["pack_cache"]) if C.H.get("pack_cache") else run / "pack"
    cache.mkdir(parents=True, exist_ok=True)
    tarp = run / ("pos%s.tar" % pp)
    if not (cache / ("pos" + pp)).is_dir():
        try:
            subprocess.run(["curl", "-sSf", "-o", str(tarp), url], check=True, timeout=900)
            with tarfile.open(tarp) as tf:
                tf.extractall(cache)
            tarp.unlink()
            for stub in (cache / ("pos" + pp)).glob("._*"):  # macOS AppleDouble stubs from Mac-made tars
                stub.unlink()
        except Exception:
            return None
    d = next((x for x in cache.rglob("pos" + pp) if x.is_dir()), None)
    if not d:
        return None
    C.H.setdefault("packs", []).insert(0, str(d.parent))
    t, _ = item_texts(item)
    return t

# ------------------------------------------------------------------ Bluesky adapter (stdlib port of post_three.py)
PDS = "https://bsky.social"; VIDEO_HOST = "https://video.bsky.app"

def _req(url, method="GET", data=None, headers=None, timeout=180):
    h = {"User-Agent": "AGNG-Posting/1.0"}; h.update(headers or {})
    body = data
    if isinstance(data, (dict, list)):
        body = json.dumps(data).encode(); h.setdefault("Content-Type", "application/json")
    r = urllib.request.Request(url, data=body, headers=h, method=method)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        raw = resp.read()
        return json.loads(raw.decode() or "null") if raw[:1] in (b"{", b"[") else raw

def _svc(sess, aud, lxm):
    q = urllib.parse.urlencode({"aud": aud, "lxm": lxm, "exp": str(int(time.time()) + 1800)})
    return _req(PDS + "/xrpc/com.atproto.server.getServiceAuth?" + q, headers={"Authorization": "Bearer " + sess["accessJwt"]})["token"]

def _pds_aud(sess):
    for svc in (sess.get("didDoc") or {}).get("service") or []:
        ep = (svc.get("serviceEndpoint") or "").rstrip("/")
        if ep.startswith("http"):
            return "did:web:" + ep.split("://", 1)[1]
    return "did:web:bsky.social"

def bluesky_post(job, account):
    pw = subprocess.run(["security", "find-generic-password", "-s", C.kc_service("bluesky", account), "-a", account, "-w"],
                        capture_output=True, text=True, timeout=10).stdout.strip()
    if not pw:
        return {"status": "FAILED", "note": "Keychain app password missing"}
    sess = _req(PDS + "/xrpc/com.atproto.server.createSession", "POST", {"identifier": account, "password": pw})
    pw = None
    lim = _req(VIDEO_HOST + "/xrpc/app.bsky.video.getUploadLimits",
               headers={"Authorization": "Bearer " + _svc(sess, "did:web:video.bsky.app", "app.bsky.video.getUploadLimits")})
    msg = str(lim.get("message") or "")
    reason = None if lim else "no upload-limits answer"
    if lim and lim.get("canUpload") is False: reason = "canUpload=false"
    elif lim.get("remainingDailyVideos") is not None and int(lim.get("remainingDailyVideos")) <= 0: reason = "remainingDailyVideos=0"
    elif str(lim.get("error") or "") in ("daily_vid_limit_exceeded", "DailyLimitExceeded"): reason = lim.get("error")
    elif "daily" in msg.lower() and "limit" in msg.lower() and "can upload" not in msg.lower(): reason = msg
    if reason:
        return {"status": "RATE_LIMITED", "note": "Bluesky daily video limit: %s" % reason}
    run = Path(job["run_dir"]); parts = [ (run / f).read_text().strip() for f in sorted(os.listdir(run)) if f.startswith("bsky_part")]
    # duplicate guard against the live feed (public read)
    feed = _req("https://public.api.bsky.app/xrpc/app.bsky.feed.getAuthorFeed?" + urllib.parse.urlencode({"actor": account, "limit": 100}))
    for f in feed.get("feed", []):
        po = f.get("post", {})
        if (po.get("record", {}).get("text") or "").strip() == parts[0].strip() and po.get("uri"):
            rk = po["uri"].rsplit("/", 1)[-1]
            return {"status": "SKIPPED", "note": "already on Bluesky (same part-1 text)",
                    "permalink": "https://bsky.app/profile/%s/post/%s" % (account, rk)}
    data = Path(job["video"]).read_bytes()
    tok = _svc(sess, _pds_aud(sess), "com.atproto.repo.uploadBlob")
    up = _req(VIDEO_HOST + "/xrpc/app.bsky.video.uploadVideo?" + urllib.parse.urlencode({"did": sess["did"], "name": os.path.basename(job["video"])}),
              "POST", data, {"Authorization": "Bearer " + tok, "Content-Type": "video/mp4"}, timeout=600)
    blob = up.get("blob")
    jid = up.get("jobId") or (up.get("jobStatus") or {}).get("jobId")
    for _ in range(120):
        if blob:
            break
        js = _req(VIDEO_HOST + "/xrpc/app.bsky.video.getJobStatus?" + urllib.parse.urlencode({"jobId": jid}),
                  headers={"Authorization": "Bearer " + _svc(sess, "did:web:video.bsky.app", "app.bsky.video.getJobStatus")})
        j = js.get("jobStatus") or js
        st = (j.get("state") or "").upper()
        if "COMPLETE" in st:
            blob = j.get("blob"); break
        if "FAIL" in st:
            return {"status": "FAILED", "note": "video job failed: %s" % j.get("error")}
        time.sleep(3)
    if not blob:
        return {"status": "FAILED", "note": "video processing timed out"}
    urls = []; root = parent = None
    for i, text in enumerate(parts):
        rec = {"$type": "app.bsky.feed.post", "text": text, "createdAt": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()), "langs": ["en"]}
        if i == 0:
            rec["embed"] = {"$type": "app.bsky.embed.video", "video": blob, "aspectRatio": {"width": 1080, "height": 1080}, "alt": ""}
        else:
            rec["reply"] = {"root": root, "parent": parent}
        out = _req(PDS + "/xrpc/com.atproto.repo.createRecord", "POST",
                   {"repo": sess["did"], "collection": "app.bsky.feed.post", "record": rec},
                   {"Authorization": "Bearer " + sess["accessJwt"]})
        ref = {"uri": out["uri"], "cid": out["cid"]}
        root = root or ref; parent = ref
        urls.append("https://bsky.app/profile/%s/post/%s" % (account, out["uri"].rsplit("/", 1)[-1]))
    return {"status": "POSTED", "permalink": urls[0], "urls": urls, "parts": len(parts)}

# ------------------------------------------------------------------ schedule
def sched_state():
    return C.read_json(C.STATE / "schedule_state.json", {})

def save_sched(s):
    C.write_atomic(C.STATE / "schedule_state.json", json.dumps(s, indent=1))

def schedule_gate(pid):
    """Returns '' if pid may post now, else the reason."""
    s = C.settings(); ss = sched_state().get(pid, {})
    now = C.now_utc()
    bu = C.parse_ts(ss.get("break_until"))
    if bu and now < bu:
        return "8-hour break until %s" % C.et_label(bu)
    last = C.parse_ts(ss.get("last_post"))
    iv = float(C.platform(pid).get("min_interval_min", 0))
    if last and now < last + timedelta(minutes=iv):
        return "pacing: next post after %s" % C.et_label(last + timedelta(minutes=iv))
    return ""

def note_posted(pid):
    s = C.settings(); allss = sched_state(); ss = allss.get(pid, {})
    ss["count"] = int(ss.get("count", s["seed_counts"].get(pid, 0))) + 1
    ss["last_post"] = C.iso()
    if s.get("per_platform_break", False) and ss["count"] >= s["batch_break_after_posts"]:
        ss["break_until"] = (C.now_utc() + timedelta(hours=s["batch_break_hours"])).isoformat(timespec="seconds")
        ss["count"] = 0
        C.log_action("auto_break", pid, {"hours": s["batch_break_hours"]}, actor="app")
    allss[pid] = ss; save_sched(allss)

# ------------------------------------------------------------------ candidate selection
def sequence(state, pid=None):
    s = state["settings"]
    rh = [i for i in state["items"] if i["kind"] == "rhizome"]
    vm = [i for i in state["items"] if i["kind"] == "voice_memo" and not i.get("hold")]
    if batch_break(state) and not (pid == "threads" and s.get("threads_during_pause", True)):
        vm = []  # every 100 actually-posted memos (incl. the 200 mark): 8-hour break
    if s.get("memos_after_rhizome", True) and not state["rhizome"]["complete"] and pid not in s.get("memo_gate_off", []):
        vm = []  # Edgar: resume voice memos only after all 100 Rhizome videos are done everywhere
    if s.get("rhizome_owner") != "agng":
        rh = []  # the existing Rhizome lane owns these posts; AGNG Posting tracks them but never double-posts
    return (rh + vm) if s["rhizome_first"] else (vm + rh)

def batch_break(state):
    """8-hour break after every 100 actually-posted memos (100, 200, ...). Returns the end time or None."""
    s = state["settings"]; b = state["batch1"]; n = b["count"]; every = int(s.get("batch_break_after_posts", 100))
    if s.get("batch_start_memo") and s.get("batch_run_size"):
        # Edgar t3594u/t3595u: the app posts N memos starting at batch_start_memo, then the 8-hour break
        if b.get("run_count", 0) < int(s["batch_run_size"]):
            return None
    elif not n or n % every:
        return None
    last = C.parse_ts(b.get("last_post_ts"))
    if not last:
        return None
    end = last + timedelta(hours=float(s.get("batch_break_hours", 8)))
    return end if C.now_utc() < end else None

def gate_reason(state):
    s = state["settings"]
    bb = batch_break(state)
    if bb:
        return "%d memos posted: 8-hour break until %s (Threads/backlog may run)" % (state["batch1"]["count"], C.et_label(bb))
    if s.get("memos_after_rhizome", True) and not state["rhizome"]["complete"]:
        return "voice memos wait until all 100 Rhizome videos are done on every platform (%s)" % ", ".join(
            "%s %d/100" % (k, v) for k, v in state["rhizome"]["done_per_platform"].items())
    return ""

def candidates(state, pid, limit=1, include_paced=False):
    p = C.platform(pid); out = []
    qf = C.X(p["queue_file"]) if p.get("queue_file") else None
    qset = None
    if qf and qf.exists():
        qset = {int(x.split()[0]) for x in qf.read_text().split("\n") if x.strip() and x.split()[0].isdigit()}
    done_ids = set()
    for cd in C.H.get("compat_done", []):
        if pid in cd.get("platforms", []) and C.X(cd["file"]).exists():
            done_ids |= set(C.X(cd["file"]).read_text().split())
    after = p.get("after", []); after_files = [C.X(f) for f in p.get("after_files", [])]
    stopped = set(C.control_flags().get("stopped", []))
    for it in sequence(state, pid):
        c = it["status"][pid]
        if c["s"] != "queued":
            continue
        if it["kind"] == "voice_memo" and done_ids and ("%03d" % it["n"]) in done_ids:
            continue  # the legacy lane already finished (or held) this memo: send log wins
        if qset is not None and it["kind"] == "voice_memo" and it["n"] not in qset and it["n"] not in C.settings().get("queue_add", []):
            continue  # this lane's own work list (e.g. Truth/FB queue_126plus.txt) leaves it out
        if after and it["kind"] == "voice_memo" and it["n"] >= int(p.get("vm_from", 1)):
            pp = "%03d" % it["n"]
            in_files = any(f.exists() and (pp in f.read_text().split() or str(it["n"]) in f.read_text().split()) for f in after_files)
            ok = in_files or all(a in stopped or not C.platform(a)["enabled"] or
                                 it["status"].get(a, {}).get("s") in ("posted", "skipped", "uncertain", "disabled") for a in after)
            if not ok:
                break  # per-memo order: wait for the earlier platform(s); never walk ahead
        if it["kind"] == "voice_memo" and it["n"] < int(p.get("vm_from", 1)) and it["n"] not in C.settings().get("vm_include", []):
            continue
        out.append(it["item"])
        if len(out) >= limit:
            break
    return out

def lane_conflict(pid):
    for name, ln in C.lanes_state().items():
        if pid in ln["platforms"] and ln["running"]:
            return "existing driver lane %s is running (pid %s)%s; AGNG Posting will not double up" % (
                name, ln["pid"], " and finishing its current memo after STOP" if ln["stop_file"] else "")
    pf = C.platform(pid).get("paused_file")
    if pf and C.X(pf[0]).exists() and pf[1] in C.X(pf[0]).read_text().split():
        return "lane pause list %s names %s (rate limit)" % (pf[0], pf[1])
    for ln, lv in C.H.get("lanes", {}).items():
        if pid in lv.get("platforms", []) and lv.get("dir"):
            for f in ("PAUSED_RATE_LIMIT.txt", "FAILED_NOT_SIGNED_IN.txt"):
                if (C.X(lv["dir"]) / f).exists():
                    return "lane %s has %s (a driver hit a limit or sign-in problem; clear it after checking)" % (ln, f)
    if C.platform(pid)["adapter"] == "codex_chrome":
        others = C.other_codex_jobs()
        if others:
            return "Chrome is busy with another Codex job (pid %s)" % ",".join(others)
        dl = C.H.get("driver_lock")
        if dl and C.X(dl).exists() and time.time() - C.X(dl).stat().st_mtime < 1200:
            return "Chrome DRIVER.lock is held (grokbot_publish lock)"
        hp = C.H.get("chrome_holder")
        if hp and C.X(hp).exists():
            parts = C.X(hp).read_text().split()
            who = parts[0] if parts else "?"
            hpid = parts[1] if len(parts) > 1 and parts[1].isdigit() else ""
            if not who.startswith("agng-") and (not hpid or C.pid_alive(hpid)):
                return "Chrome is held by lane %s (pid %s, %s)" % (who, hpid or "?", os.path.basename(hp))
        if CHROME_BUSY["job"]:
            return "Chrome busy with AGNG job %s" % CHROME_BUSY["job"]
    return ""

# ------------------------------------------------------------------ execution
def record(job, res, dry):
    row = {"item": job["item"], "platform": job["platform"], "account": job["account"], "ts": C.iso(),
           "ts_et": C.et_label(), "host": C.HOST, "run_id": job.get("run_id"), "adapter": job["adapter"],
           "status": res.get("status"), "permalink": res.get("permalink", ""), "note": res.get("note", "")}
    if res.get("urls"):
        row["urls"] = res["urls"]
    C.append_jsonl(C.STATE / ("dryrun.jsonl" if dry else "results.jsonl"), row)
    return row

def dry_run(pid, items=None, count=2):
    state = C.build_state()
    items = items or candidates(state, pid, limit=count)
    out = []
    if not items:
        row = {"item": "-", "platform": pid, "status": "DRYRUN", "ts": C.iso(), "ts_et": C.et_label(), "host": C.HOST,
               "note": "nothing eligible: " + (gate_reason(state) or "queue empty") + ("; Rhizome items are owned by the Rhizome lane" if state["settings"].get("rhizome_owner") != "agng" else "")}
        C.append_jsonl(C.STATE / "dryrun.jsonl", row); out.append(row)
    for it in items:
        job = prepare(it, pid, dry=True)
        gate = schedule_gate(pid); conflict = lane_conflict(pid)
        dup = state_cell(state, it, pid)
        res = {"status": "DRYRUN", "note": "; ".join(filter(None, [
            "would SKIP: " + job["skip"] if job.get("skip") else "",
            "BLOCKED: " + "; ".join(job["blockers"]) if job["blockers"] else "ready",
            "already %s" % dup if dup not in ("queued",) else "",
            "schedule: " + gate if gate else "schedule: clear",
            "lane: " + conflict if conflict else "lane: clear",
            "; ".join(job["notes"])]))}
        row = record(job, res, True)
        row["run_dir"] = job.get("run_dir", ""); row["cmd"] = " ".join(job.get("cmd", []))[:400]
        out.append(row)
    C.log_action("dry_run", pid, {"items": items}, actor="owner")
    return out

def state_cell(state, item, pid):
    for i in state["items"]:
        if i["item"] == item:
            return i["status"][pid]["s"]
    return "unknown"

def run_live(job):
    pid = job["platform"]; p = C.platform(pid)
    C.append_jsonl(C.STATE / "claims.jsonl", {"item": job["item"], "platform": pid, "status": "CLAIMED", "ts": C.iso(), "host": C.HOST, "route": "agng-posting"})
    try:
        if job.get("skip"):
            res = {"status": "SKIPPED", "note": job["skip"]}
        elif p["adapter"] == "bsky_api":
            res = bluesky_post(job, p["account"])
        else:
            CHROME_BUSY["job"] = job["run_id"]
            run = Path(job["run_dir"])
            hp = C.X(C.H["chrome_holder"]) if C.H.get("chrome_holder") else None
            jp = C.X(p["lane_job_pid"]) if p.get("lane_job_pid") else None
            dl = None
            if job.get("video") and os.path.isfile(job["video"]) and not job.get("text_only"):
                pp = job["item"][2:]
                dl = Path.home() / "Downloads" / ("vm%s-agng-%s.mp4" % (pp, pid.split("_")[0].split(".")[0]))
                try:
                    if dl.exists(): dl.unlink()
                    try: os.link(job["video"], dl)
                    except Exception: shutil.copyfile(job["video"], dl)
                    pf = run / "prompt.txt"
                    pf.write_text(pf.read_text().replace(job["video"], str(dl)) +
                                  "\nFILE PICKER FALLBACK: in the picker click Downloads in the sidebar, type %s, Open.\n" % dl.name)
                except Exception:
                    dl = None
            if hp:
                hp.write_text("agng-%s %d %s %s\n" % (pid, os.getpid(), job["item"][2:], time.strftime("%Y-%m-%d %H:%M:%S")))
            try:
                with open(run / "prompt.txt") as fin, open(run / "events.jsonl", "w") as fo, open(run / "stderr.txt", "w") as fe:
                    pr = subprocess.Popen(job["cmd"], stdin=fin, stdout=fo, stderr=fe, cwd=str(run))
                    if jp:
                        jp.write_text(str(pr.pid))
                    C.append_jsonl(C.STATE / "jobs.jsonl", {"pid": pr.pid, "run_id": job["run_id"], "ts": C.iso()})
                    pr.wait()
            finally:
                if jp and jp.exists():
                    jp.unlink()
                if hp and hp.exists() and hp.read_text().startswith("agng-"):
                    hp.unlink()
                if dl and dl.exists():
                    dl.unlink()
            rows = C.read_jsonl(run / "results.jsonl")
            res = rows[-1] if rows else {"status": "UNCERTAIN", "note": "no result line written"}
            last = run / "last.txt"
            if last.exists() and WARN_RE.search(last.read_text(errors="replace")) and res.get("status") != "POSTED":
                res["note"] = (res.get("note", "") + " | last: " + last.read_text(errors="replace")[:200]).strip(" |")
    except Exception as e:
        res = {"status": "FAILED", "note": "adapter error: %s" % str(e)[:200]}
    finally:
        CHROME_BUSY["job"] = None
    text = json.dumps(res)
    try:
        rf = Path(job.get("run_dir", "")) / "results.jsonl"
        if job.get("run_dir") and rf.exists():
            text += " " + rf.read_text(errors="replace")
    except Exception:
        pass
    if res.get("status") in ("RATE_LIMITED", "BLOCKED", "FAILED", "UNCERTAIN") or WARN_RE.search(text):
        (C.CONTROL / ("STOP_" + pid)).write_text("auto-stop %s: %s\n" % (C.iso(), res.get("note", "")[:300]))
        C.log_action("auto_stop_platform", pid, {"reason": res.get("note", "")[:300]}, actor="app")
        if res.get("status") not in ("POSTED", "FAILED", "UNCERTAIN"):
            res["status"] = "RATE_LIMITED"
    row = record(job, res, False)
    if res.get("status") == "POSTED":
        note_posted(pid)
    try:
        after_memo_hooks(job["item"])
    except Exception as e:
        C.append_jsonl(C.STATE / "errors.jsonl", {"ts": C.iso(), "where": "after_memo_hooks", "err": str(e)[:200]})
    return row

def after_memo_hooks(item):
    """Keep today's lane hand-offs working after cut-over: append the memo to the legacy driver_done files
    (the Studio FB lane and the Mini->Studio sync read them) once every platform in that group is done,
    then free the shared pack cache (Mini disk floor)."""
    if not item.startswith("vm"):
        return
    pp = item[2:]
    done = {}
    for r in C.read_jsonl(C.STATE / "results.jsonl"):
        if r.get("item") == item and str(r.get("status", "")).upper() in ("POSTED", "SKIPPED", "UNCERTAIN"):
            done[r["platform"]] = True
    st = C.build_state(); cell = next((i for i in st["items"] if i["item"] == item), None)
    for g in C.H.get("compat_done", []):
        plats = g["platforms"]
        # only real outcomes count; a disabled or stopped platform is NOT done (it would hide the memo from that lane later)
        ok = all(done.get(pl) or (cell and cell["status"].get(pl, {}).get("s") in ("posted", "skipped", "uncertain")) for pl in plats)
        f = C.X(g["file"])
        if ok and f.parent.exists():
            have = f.read_text().split() if f.exists() else []
            if pp not in have and str(int(pp)) not in have:
                with open(f, "a") as fh:
                    fh.write(pp + "\n")
                C.log_action("compat_done", item, {"file": g["file"]}, actor="app")
            if g.get("cleanup_pack") and C.H.get("pack_cache"):
                d = C.X(C.H["pack_cache"]) / ("pos" + pp)
                if d.is_dir():
                    shutil.rmtree(d, ignore_errors=True)

def status(msg, **kw):
    d = {"ts": C.iso(), "ts_et": C.et_label(), "msg": msg}; d.update(kw)
    C.write_atomic(C.STATE / "dispatch_status.json", json.dumps(d))

def tick():
    f = C.control_flags()
    if not f["dispatch_on"]:
        status("Dispatcher OFF (default). Turn it on in Dispatch."); return
    live = f["live"]
    state = C.build_state()
    blocked = {}
    mine = [pid for pid in C.ORDER if C.platform(pid)["host"] == C.HOST and C.platform(pid)["enabled"] and C.platform(pid)["adapter"] != "none"]
    ranked = []
    for pid in mine:
        if pid in f["stopped"]:
            blocked[pid] = "STOP"; continue
        g = schedule_gate(pid) or lane_conflict(pid)
        if g:
            blocked[pid] = g; continue
        c = candidates(state, pid)
        if not c:
            blocked[pid] = gate_reason(state) or "nothing queued"; continue
        seq = [i["item"] for i in sequence(state, pid)]
        rank = (seq.index(c[0]), C.ORDER.index(pid))
        ranked.append((rank, pid, c[0]))
    if not ranked:
        status("Nothing eligible right now", blocked=blocked, live=live); return
    ranked.sort()
    job = None
    for _, pid, item in ranked:
        j = prepare(item, pid, dry=not live)
        if j["blockers"] and all(b.startswith("WAIT:") for b in j["blockers"]) and not j.get("held"):
            blocked[pid] = "; ".join(j["blockers"])  # this platform waits; let the next platform take the free slot
            continue
        job = j
        break
    if job is None:
        status("Waiting: %s" % "; ".join("%s: %s" % kv for kv in blocked.items() if kv[1].startswith("WAIT")), blocked=blocked, live=live)
        return
    last = C.read_json(C.STATE / "dispatch_last.json", {})
    if not live and last.get("key") == item + pid and time.time() - last.get("t", 0) < 600:
        status("Dry-run idle: %s → %s already rehearsed in the last 10 min" % (item, pid), blocked=blocked, live=False); return
    C.write_atomic(C.STATE / "dispatch_last.json", json.dumps({"key": item + pid, "t": time.time()}))
    if job.get("held"):
        if live:
            record(job, {"status": "SKIPPED", "note": "HOLD_ID_SCAN (held; number never logged)"}, False)
            after_memo_hooks(item)
        status("Held %s on %s (ID scan / hold list); moving on" % (item, pid), blocked=blocked, live=live)
        return
    if job["blockers"] and all(b.startswith("WAIT:") for b in job["blockers"]):
        status("Waiting: %s" % "; ".join(job["blockers"]), blocked=blocked, live=live)
        return
    if job["blockers"]:
        status("Blocked %s %s" % (item, pid), blocked=blocked, job_blockers=job["blockers"], live=live)
        C.append_jsonl(C.STATE / "results.jsonl" if live else C.STATE / "dryrun.jsonl",
                       {"item": item, "platform": pid, "status": "BLOCKED_PREP", "ts": C.iso(), "host": C.HOST, "note": "; ".join(job["blockers"])[:300]})
        if live:
            (C.CONTROL / ("STOP_" + pid)).write_text("blocked at prep: %s\n" % "; ".join(job["blockers"])[:300])
            C.log_action("auto_stop_platform", pid, {"reason": "; ".join(job["blockers"])[:300]}, actor="app")
        return
    if not live:
        record(job, {"status": "DRYRUN", "note": "dispatcher dry run (LIVE is off)"}, True)
        status("Dry-run dispatched %s → %s" % (item, pid), blocked=blocked, live=False)
        return
    status("Posting %s → %s" % (item, pid), blocked=blocked, live=True, run_id=job["run_id"])
    if C.platform(pid)["adapter"] == "codex_chrome":
        CHROME_BUSY["job"] = job["run_id"]  # claim Chrome before the worker thread starts (no second tick in between)
        threading.Thread(target=run_live, args=(job,), daemon=True).start()
    else:
        run_live(job)

def loop(stop_evt):
    while not stop_evt.is_set():
        try:
            with LOCK:
                tick()
        except Exception as e:
            status("dispatcher error: %s" % str(e)[:200])
        stop_evt.wait(C.settings()["dispatch_tick_s"])
