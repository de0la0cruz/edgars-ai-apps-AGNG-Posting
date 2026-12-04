# Ollama play test

`play/ollama_play.py` clones this repo's HEAD into a scratch folder, starts that
copy of AGNG Posting on `127.0.0.1:8899`, and lets a local Qwen model (through
Ollama) drive a short read-only session through the app's own HTTP interface.
The live working copy and its runtime state are never started or touched, and
the test checks that dispatch and live posting are both off in the test copy.

    python3 play/ollama_play.py                # default model qwen2.5:7b-instruct

Each run writes `play/results/<slug>-<host>-<UTC>.json` and
`play/results/latest-<host>.json` (pass/fail, model, host, timestamps, steps).
A pass is a test fact, not a release claim.
