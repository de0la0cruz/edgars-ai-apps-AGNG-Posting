# AGNG Posting

Local posting app for Edgar's AGNG work: the **Rhizome 100** and the **200 voice memos**, to X (@pornotheologist), Facebook (AntiGod NotGod page), Instagram (@pure_atheologist, @edgar.dela.cruz), Bluesky (edgarinthemoment.bsky.social), YouTube (@Daidalos_Zeus, UCu8m4hZOpTtpmazTa3WffRg) and Threads (@pure_atheologist). Truth Social @daidalos is listed but disabled.

Python 3.9+ standard library only. No passwords, tokens or cookies in any file.

## Where it lives
| Where | Path | URL | Role |
|---|---|---|---|
| Mac Studio | `~/Desktop/AGNG-Posting/` · launchers `~/Desktop/AGNG Posting.app` and `~/Desktop/AGNG Posting.command` | http://127.0.0.1:8787/ | **master**: Facebook, IG @edgar.dela.cruz, Bluesky, YouTube; merges all state |
| Mac Mini | `~/Desktop/AGNG-Posting/` · launcher `~/Desktop/AGNG Posting.command` | http://127.0.0.1:8789/ | X, IG @pure_atheologist, Threads |
| Box | `/workspace/agng-posting/` | http://127.0.0.1:8788/ | mirror view + `sync.py` |

Start at login: a LaunchAgent was tried on the Studio, but macOS privacy protection blocks background processes from reading `~/Desktop`, so it was removed. Use the Desktop launcher. The first launch may ask to allow access to the Desktop folder.

## Files
- `app.py`: web server, collector (every 60 s) and dispatcher thread. CLI: `--collect-once`, `--export`, `--dryrun PLATFORM [ITEM…]`, `--port N`
- `agng_core.py`: queue, ledger import and dedupe, rules, state, mirror
- `agng_dispatch.py`: adapters (Codex CLI Chrome, Bluesky API), schedule gates, dispatcher
- `config/hosts.json` (paths per Mac), `config/platforms.json` (accounts, adapters, pacing), `config/HOST` (which Mac this copy is)
- `data/ARCHIVE_CATALOG.csv`: the 2,312-memo catalog
- `docs/`: HELP.md, SCHEDULE_RULES.md, MIRROR.md, ROUTINES.txt, sop/*.md (all also shown inside the app)
- `state/`: state.json + actions.jsonl (mirrored), actions_local.jsonl, results.jsonl, claims.jsonl, dryrun.jsonl, runs/<run>/ (texts, prompt, command, result), control/ (DISPATCH_ON, LIVE, STOP_<platform>), settings.json, schedule_state.json
- `inbox/`: peer state files the agent drops on the master. `outbox/`: this Mac's export for the master

## Safety model
- Dispatcher **OFF** by default (`state/control/DISPATCH_ON` absent). Even when it's ON, nothing posts until **LIVE** is enabled (`state/control/LIVE`, which asks you to type LIVE). Until then everything is a dry run.
- Dedupe covers posted.jsonl (box), every driver's all_results.jsonl and claims.jsonl, the Rhizome lane's results files, and AGNG Posting's own results and claims. Each post is claimed before it runs.
- A platform won't dispatch while its old driver lane is running without a STOP file, while another Codex computer-use job holds Chrome on that Mac, or while studio_chrome.holder is held.
- Any warning or block writes `STOP_<platform>`. The 5 GB disk floor and the Threads 5:00 cap are enforced.
- The existing drivers are never restarted or killed. Their only control is their own STOP file (Driver Lanes screen, confirm dialog, logged).

## Credentials
Accounts & Credentials stores a login straight into the macOS Keychain (`security -i` on stdin, so the value never appears in argv, logs or files) as `AGNG Posting/<platform>/<account>`. Only the Bluesky adapter reads one. Chrome adapters rely on Chrome already being signed in and never type passwords. Instagram signs in with Continue with Facebook. YouTube: never click Verify. Only present/missing flags reach the mirror.

## Mirror (Studio ⇄ box ⇄ Mini)
The Macs and the box can't reach each other directly (no Studio→Mini SSH key), so the agent carries the files:
1. Box: `cd /workspace/agng-posting && python3 sync.py export` writes `outbox/host_state_box.json` and `outbox/actions_box.jsonl`.
2. Mini: `cd ~/Desktop/AGNG-Posting && /usr/bin/python3 app.py --export`, then CopyToBox both outbox files into `/workspace/agng-posting/relay/`.
3. CopyFromBox the four files into the Studio's `~/Desktop/AGNG-Posting/inbox/`.
4. Studio: `/usr/bin/python3 app.py --collect-once` (or wait up to 60 s for the running app).
5. CopyToBox the Studio's `state/state.json` and `state/actions.jsonl` into `/workspace/agng-posting/state/`, and CopyFromBox the same two files into the Mini's `~/Desktop/AGNG-Posting/state/`.
6. Verify: `python3 sync.py verify` on the box, `shasum -a 256 state/state.json state/actions.jsonl` on the Macs. The hashes must match.
The master rewrites state.json only when its content changes, so copies made after a sync stay byte-identical until something new happens.

## Recurring sync routine (prompt to paste)
> Every 2 hours from 8 AM to midnight ET, sync AGNG Posting. Do not post, dispatch, toggle anything, or touch any driver, STOP file or schedule. (1) On the box, run `cd /workspace/agng-posting && python3 sync.py export`. (2) On the Mac Mini (ec55850d-8914-40e2-afb3-bdf0e8476172), run `cd ~/Desktop/AGNG-Posting && /usr/bin/python3 app.py --export`, then CopyToBox `~/Desktop/AGNG-Posting/outbox/host_state_mini.json` and `actions_mini.jsonl` into `/workspace/agng-posting/relay/`. (3) CopyFromBox `/workspace/agng-posting/outbox/host_state_box.json`, `/workspace/agng-posting/outbox/actions_box.jsonl`, `/workspace/agng-posting/relay/host_state_mini.json` and `/workspace/agng-posting/relay/actions_mini.jsonl` to the Mac Studio (46e57831-ef46-426d-857d-81572bbb9e31) folder `~/Desktop/AGNG-Posting/inbox/`. (4) On the Studio, run `cd ~/Desktop/AGNG-Posting && /usr/bin/python3 app.py --collect-once`. (5) CopyToBox the Studio's `~/Desktop/AGNG-Posting/state/state.json` and `state/actions.jsonl` into `/workspace/agng-posting/state/`, and CopyFromBox both onto the Mini at `~/Desktop/AGNG-Posting/state/`. (6) Compare the sha256 on all three (`python3 sync.py verify` on the box, `shasum -a 256` on the Macs). Message me only if a Mac is unreachable, a hash mismatches, a platform shows STOPPED or RATE_LIMITED, or batch 1 reaches 200. Otherwise stay silent.

## Token saving
Posting, pacing, dedupe and status now run locally: Codex CLI on the Macs drives Chrome, Python calls the Bluesky API, and the collector refreshes state every 60 s at no agent cost. The agent doesn't need turns for ten-by-ten reconciles, progress polling or dispatching. It reads the mirrored `state.json` (`python3 sync.py status`) only when asked, plus the one slow sync routine above.
