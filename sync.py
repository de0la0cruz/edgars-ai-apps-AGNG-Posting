#!/usr/bin/env python3
"""Box-side mirror helper for AGNG Posting.
  python3 sync.py export   -> writes outbox/host_state_box.json + outbox/actions_box.jsonl (carry to Studio inbox/)
  python3 sync.py verify   -> prints sha256 of state/state.json and state/actions.jsonl (compare with the Studio)
  python3 sync.py status   -> one-line summary from the mirrored state.json (what the agent reads on demand)
"""
import json, sys
import agng_core as C
cmd = (sys.argv[1:] or ["status"])[0]
if cmd == "export":
    print("\n".join(C.export_outbox()))
elif cmd == "verify":
    for f in ("state.json", "actions.jsonl"):
        p = C.STATE / f
        print("%s  %s" % (C.sha256_file(p) if p.exists() else "MISSING", p))
elif cmd == "status":
    s = C.read_json(C.STATE / "state.json", {})
    if not s:
        print("no mirrored state.json yet"); sys.exit(1)
    pp = s["platforms"]
    print("AGNG Posting state %s | batch1 %d/%d | rhizome posted %s | %s" % (
        s.get("generated_et"), s["batch1"]["count"], s["batch1"]["cap"],
        ", ".join("%s %d" % (k, v) for k, v in s["rhizome"]["posted_per_platform"].items()),
        " ; ".join("%s vm%d/rh%d" % (pp[k]["label"], pp[k]["posted_vm"], pp[k]["posted_rh"]) for k in s["order"])))
else:
    print(__doc__)
