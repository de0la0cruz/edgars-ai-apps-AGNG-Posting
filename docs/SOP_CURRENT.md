# AGNG Posting: current SOP (as of Thu Nov 26, 2026, 7:45 AM ET)

Sources: Edgar's standing rules (t3072u, t3116u, t3139u, t3475u-t3489u, t3550u, t3560u-t3578u), lane SOP.md files, and the lane drivers saved under lanes/.

## Platform order (t3562u): every video goes to all eight, in this order
1. X @pornotheologist
2. Facebook page AntiGod NotGod (page only)
3. Instagram @pure_atheologist
4. Instagram @edgar.dela.cruz
5. Threads @pure_atheologist
6. Bluesky edgarinthemoment.bsky.social
7. Truth Social @daidalos
8. YouTube @Daidalos_Zeus

Active set right now (t3567u, 7:36 AM ET): X, Facebook, both Instagrams, Threads, Truth Social. Bluesky and YouTube are rate-limited and resume tonight.

## Queue and cadence
- Strict sequential catalog order; no random picks. Skipped/held numbers don't count.
- Batches of 100 actually-posted memos, then an 8-hour break; batch 1 ends at 200, then a six-day break. No clock cutoff.
- Every 10 memos: reconcile all platforms (reconcile_gate.py) and catch up any that fell behind before the next ten. A rate-limited platform is not forced: stop it, keep its backlog, then 10/day for six days after the limit lifts.
- During each 8-hour pause, Threads and backlog posting resume, then stop before the next batch so Chrome is free.
- Holds: 91 and 119 (current), plus 99 (still held). Pre-post ID-scan holds are added automatically.

## Captions and media
- Verbatim, word-for-word transcript in Edgar's voice; never a summary. No hashtags added.
- Anonymize only four names: Lionel, Samantha, Christine Stevens, Judge Tricia Dare.
- Visuals: artsy images; no nudity of any kind (no nipples, buttocks, artistic nudes). Lionel, Samantha, Christine Stevens, Judge Tricia Dare and Joy Dominick never appear.
- Video at 1080p.
- Instagram: over the limit, cut at a word boundary ending "et cetera".
- Threads and Bluesky: long captions threaded with minimal parts, full verbatim. Threads never skips: a video over 5:00 goes out as a text-only thread (t3566u).
- Truth Social: part 1 only, cut with "et cetera" to fit; no replies.
- Facebook: Reel when it accepts the full video, otherwise a regular page video; never truncate.

## Safety
- Stop a platform on any warning, block, rate limit or verification prompt.
- YouTube: never click Verify.
- Instagram sign-in: Continue with Facebook, done by Edgar. The app never types passwords or tokens and stores none (Keychain flags only).
- Pre-post visual ID scan (hooks/prepost_id_scan_fast.py): SSN/ITIN/card patterns hold the memo; the number is never logged.
- Mini keeps 5 GB free disk.
- One Chrome lane per browser profile (studio_chrome.holder on the Studio).

## Reporting
Rundown only (t3563u): once a memo is live on all eight platforms (or all non-rate-limited ones), send one rundown listing every platform with its link or the reason it isn't there, in sequential memo order. No piecemeal updates.
