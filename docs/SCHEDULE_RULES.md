# Posting schedule and rules

These are Edgar's rules as of Nov 25, 2026. AGNG Posting enforces the ones marked **(enforced)**; the rest are instructions every adapter prompt carries.

## What gets posted, in what order
- **Rhizome 100 first (enforced)**: AGNG Rhizome 001–100 (17 folders from AGNG-Rhizome-100-Videos-17-Folders.zip) post before the voice memos resume. Toggle: Schedule › Rhizome first.
- **Then the 200 voice memos (enforced)** in strict catalog order (ARCHIVE_CATALOG.csv positions), from 109 upward on X, Facebook, both Instagrams, YouTube and Threads; Bluesky catches up from 1.
- **Holds (enforced)**: 16 (nearly silent, 0-word transcript), 91 (caption problem, incomplete transcript), 99 (1.15 s of silence) stay held until Edgar decides.
- **Already posted (enforced)**: anything in posted.jsonl, a driver's all_results.jsonl / claims.jsonl, or AGNG Posting's own results/claims is never posted again on that platform (e.g. 195, 252, 254).
- **Per-memo platform order**: X, Facebook (AntiGod NotGod page), IG @pure_atheologist, IG @edgar.dela.cruz, Bluesky, YouTube, Threads. Truth Social @daidalos is listed but disabled. On each Mac the dispatcher always picks the lowest item first and breaks ties in this order **(enforced per Mac)**.

## Pacing
- **Minimum minutes between posts per platform (enforced)**, editable in Schedule.
- **100 actual posts, then an 8-hour break (enforced per platform)**. The counter is in Schedule › Posts this window. "End break" ends it early (logged).
- **Batch 1 is 200 memos (enforced)**: when 200 unique memos have an X or Instagram post, voice-memo dispatch stops. Then a six-day break, then the follows (manual, not automated).
- Ten-by-ten reconcile was the agent-era gate; the app replaces it with the per-item dedupe and per-platform status.

## Captions — verbatim
- Captions and transcripts are the words of the video, unedited. No hashtags added.
- Anonymize only Lionel, Samantha, Christine Stevens and Judge Tricia Dare (already done in the packs; never mention Samantha publicly).
- **Instagram (enforced)**: captions over 2,200 characters are cut at a word and end with "… et cetera".
- **Threads (enforced)**: minimal threading into ≤500-character parts (packs ship part01.txt…); videos over 5:00 are skipped on Threads (LENGTH_SKIP), never truncated.
- **Bluesky (enforced)**: minimal threading into ≤300-character parts numbered (i/n); video on the first post.
- X: one long post (X Premium). Facebook: one post, Reel if accepted, else regular page video; never trim.
- YouTube: title from the catalog / Rhizome title (≤100 chars), description verbatim (≤5,000, "et cetera" cut). Never click Verify; stop at the daily upload limit.

## Safety
- **Stop a platform on any warning or block (enforced)**: rate limit, "try again later", spam, temporarily blocked, verification prompts, daily limits. The platform gets a STOP in AGNG Posting and must be resumed by you.
- **No double driving (enforced)**: a platform will not dispatch while its existing driver lane is running without a STOP file, while another Codex Chrome job is running on that Mac, or while studio_chrome.holder is held.
- **Disk floor (enforced)**: never fetch a pack when free disk is within 1 GB of the 5 GB floor.
- Images: artsy and beautiful (his art, solo photos of his son, nature, public-domain modern art for Rhizome); no nudity, no protected people. No sexual content of a real person's likeness.
- Never type passwords; never extract session tokens or cookies; never write to iCloud.
