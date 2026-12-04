# SOP — Bluesky edgarinthemoment.bsky.social
- **Runs on**: Mac Studio, no browser. Adapter = stdlib port of the box scripts (`/workspace/bsky-pending-videos/post_three.py`, `/workspace/voice-memo-posts/post_bsky2.py`): createSession → getUploadLimits → uploadVideo via video.bsky.app → poll job → createRecord thread.
- **Credential**: the app password is read from the macOS Keychain item `AGNG Posting/bluesky/edgarinthemoment.bsky.social` (enter it on the Credentials screen). On the box the scripts read `/home/box/secrets/bluesky.env` (location only).
- **Threading**: minimal, ≤300 characters per part, numbered (i/n), video on part 1, verbatim.
- **Limits**: video < 100 MB; if `canUpload` is false or `remainingDailyVideos` is 0 → RATE_LIMITED, STOP.
- **Duplicate guard**: checks the last 100 posts of the public feed for the same opening text before posting.
- **Pacing**: 100 posts then an 8-hour break. Seed the counter in Schedule if Bluesky already posted part of a batch elsewhere.
- **Note**: the agent's box executor was also posting Bluesky; don't run both at once.
