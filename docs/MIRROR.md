# How the mirror works

- **Master**: the Mac Studio app (`~/Desktop/AGNG-Posting`). Every 60 s its collector merges its own state with the latest `inbox/host_state_<host>.json` + `inbox/actions_<host>.jsonl` from the Mini and the box, then writes `state/state.json` and `state/actions.jsonl`. It rewrites them only when the content changes, so copies stay byte-identical.
- **Peers**: the box (`/workspace/agng-posting`) and the Mini (`~/Desktop/AGNG-Posting`) write their own `outbox/host_state_<host>.json` and `outbox/actions_<host>.jsonl` (run `python3 sync.py export`, or the app does it every 60 s).
- **Bridge**: the Macs and the box can't reach each other directly, so the agent carries the files: box/Mini outbox → Studio inbox, then Studio `state/state.json` + `state/actions.jsonl` → box and Mini `state/`. `python3 sync.py verify` prints the sha256 of both files on each side.
- **What never travels**: passwords, tokens, cookies. Credentials appear only as present/missing flags.
- **Token saving**: the agent no longer polls lanes or dispatches posts. It reads `state.json` only when you ask, and one sync routine can carry the files on a slow schedule.
