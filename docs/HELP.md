# AGNG Posting — Help

AGNG Posting is a local app that posts the **Rhizome 100** and the **200 voice memos** to X, Facebook, Instagram (two accounts), Bluesky, YouTube and Threads, from your own Macs. It runs at `http://127.0.0.1:8787` on the Mac Studio, `:8789` on the Mac Mini and `:8788` on the agent's box (a mirror view).

## Screens
- **Overview**: batch-1 count of 200 (unique memos with at least one X or Instagram post), Rhizome progress, each platform's totals and latest link, which Mac runs it, its STOP state and schedule gate, each Mac's last state time, and recent actions.
- **Queue**: every item in posting order with a status per platform: queued, posting/claimed, posted (click to open), uncertain, skipped (hold, LENGTH_SKIP, before lane start), blocked/failed, disabled. Filter by Rhizome / voice memos / still-queued, or search.
- **Dispatch**: turn this Mac's dispatcher ON/OFF; switch LIVE posting on (you type LIVE) or back to dry run; Stop/Resume a platform; end an 8-hour break early; "Dry-run next 2" rehearses the next two items for a platform. The table shows results and dry runs with links to each run's prompt and job file.
- **Schedule & Rules**: Rhizome-first, holds, batch cap, break rule, and per-platform spacing and start number, plus the full rule text.
- **Archive**: every completed post imported from posted.jsonl, the drivers' all_results.jsonl and claims, and AGNG Posting's own results, with links.
- **Files**: where each Rhizome video and voice-memo pack lives on each Mac. Files are referenced in place.
- **Accounts & Credentials**: every account; credential status as present/missing only; a form that stores a login straight into this Mac's Keychain.
- **Driver Lanes**: the drivers that were already running (Mini driver2, Studio Facebook, Studio Truth) and their STOP files. The only control is creating/removing a STOP file, which the driver itself checks between posts. AGNG Posting never kills or restarts them.
- **Mirror**: sha256 of the shared state.json / actions.jsonl, collector heartbeat, inbox, and a "test action" button.
- **Routines**, **SOPs** (one page per platform), **Help** (this page; replay the walkthrough here).

## Adapters
- X, IG @pure_atheologist, Threads → **Mac Mini**, Codex CLI Chrome run (same command as the Mini `mkrun.sh`), one platform per run.
- Facebook, IG @edgar.dela.cruz, YouTube → **Mac Studio**, Codex CLI Chrome run (Facebook prompt from `codex-fb/mkrun.sh`).
- Bluesky → **Mac Studio**, direct Bluesky API (stdlib port of the box's post_three.py), app password from the Keychain.
- Truth Social → listed, disabled.
Each run gets a folder `state/runs/<time>-<item>-<platform>/` with the exact texts, the prompt, the command and the result line.

## Dispatching safely
1. Open Dispatch and press **Dry-run next 2** for a platform. Read the result: ready / BLOCKED (missing files, missing credential, lane busy) / would SKIP.
2. Press **Turn dispatcher ON**. With LIVE off it only rehearses, one item at a time, logged as DRYRUN.
3. When you're ready, **Enable LIVE posting…** and type LIVE. Real posts start on the next tick (20 s), one Chrome job at a time per Mac.
4. Any warning or block puts a STOP on that platform. Fix the cause, then **Resume**.
Guards: dedupe against every log, claims before each post, no dispatch while that platform's old driver lane runs without STOP or another Codex Chrome job is running, Chrome holder respected, 5 GB disk floor.

## Credentials
Type a login on Accounts & Credentials. It goes straight into the macOS Keychain under `AGNG Posting/<platform>/<account>`; it's never written to a file, log or the mirror. Only Bluesky needs one (its app password). The Chrome adapters rely on Chrome already being signed in and never type passwords. Instagram signs in with **Continue with Facebook**. YouTube: **never click Verify**.

## How it saves tokens
Before, every status check, ten-by-ten reconcile and dispatch was an agent turn. Now the posting loop runs locally on the Macs (Codex CLI and a Python Bluesky client), and the collector keeps state.json current every 60 s at no agent cost. The agent only reads the mirrored state.json when you ask, plus one slow sync routine if you want it, so the frequent progress routines can be retired.

## Running it
- Studio: double-click **AGNG Posting.app** (or **AGNG Posting.command**) on the Desktop. It starts the server if needed and opens the browser. (Start-at-login isn't installed: macOS blocks background agents from reading the Desktop folder. The first launch may ask to allow Desktop access.)
- Mini: double-click **AGNG Posting.command** on the Mini's Desktop.
- Terminal: `python3 app.py` · `python3 app.py --dryrun facebook vm116 vm117` · `python3 app.py --collect-once`.
- Stop the server: `pkill -f 'AGNG-Posting.*app.py'` or `pkill -f 'Python app.py'` started from this folder; it restarts on the next launcher double-click.

## Correct operating flow (fixed 2026-11-25, 9 PM ET)
1. **One app per Mac, one dispatcher.** Studio runs FB, Bluesky (API), YouTube, IG @edgar.dela.cruz, Truth (disabled). Mini runs X, IG @pure_atheologist, Threads. Each host's app posts only its own platforms; state merges through the mirror.
2. **Posting goes through the app's Dispatcher**, not ad-hoc CLI calls. Agents read `state/state.json` and use the app endpoints (`/api/dryrun`, `/api/control`), they don't launch drivers by hand for anything the app owns.
3. **Credentials** come from the macOS Keychain (`AGNG Posting/<platform>/<account>`) and the signed-in Chrome profile. Nothing is stored in the app.
4. **Dry run first** for every connected account (Dispatch → Dry run), then Dispatcher ON, then LIVE.
5. **Rhizome first.** The Rhizome 100 are posted by the existing Rhizome lane (Studio FB lane, Mini X/IG/Threads lane, box Bluesky/YouTube/IG-edgar lane). Setting `rhizome_owner = "rhizome-lane"` means AGNG Posting tracks those posts but never double-posts them, and its Codex jobs wait while a Rhizome job holds Chrome. Set it to `"agng"` only when the Rhizome lane is retired.
6. **Memos after Rhizome.** With `memos_after_rhizome = true`, voice memos stay gated until every platform shows 100/100 Rhizome done (posted, uncertain or skipped). Then the dispatcher resumes memos in catalog order automatically. Do not also restart the old memo drivers at that point; the app's lane guard will refuse to double up if one is running.
7. **Any FAILED/UNCERTAIN/BLOCKED/RATE_LIMITED result stops that platform** (STOP file) until a human clears it.
