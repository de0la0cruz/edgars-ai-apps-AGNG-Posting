#!/usr/bin/env python3
"""Faster pre-post ID scan. Exit 0=CLEAN, 2=HOLD, 1=error. Never prints matched numbers."""
import argparse, re, subprocess, sys, tempfile, shutil, os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import pytesseract
from PIL import Image, ImageOps

# Prevent each tesseract from spawning many OMP threads (4 workers would oversubscribe).
os.environ["OMP_THREAD_LIMIT"] = "1"
os.environ["OMP_NUM_THREADS"] = "1"

SSN_DASH = re.compile(r"\b\d{3}[\-–—]\d{2}[\-–—]\d{4}\b")
SSN_SPACE = re.compile(r"\b\d{3}[ \u00A0]\d{2}[ \u00A0]\d{4}\b")
ITIN_DASH = re.compile(r"\b9\d{2}[\-–—]\d{2}[\-–—]\d{4}\b")
CARD_GROUPED = re.compile(r"\b(?:\d[ \-–—]?){13,19}\b")

def luhn_ok(digits: str) -> bool:
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    s, alt = 0, False
    for ch in digits[::-1]:
        n = ord(ch) - 48
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        s += n
        alt = not alt
    return s % 10 == 0

def classify(text: str):
    if SSN_DASH.search(text) or ITIN_DASH.search(text):
        return "ssn_or_itin_dashed"
    if SSN_SPACE.search(text):
        return "ssn_spaced"
    for m in CARD_GROUPED.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            return "card_number"
    return None

def scan_frame(path: Path):
    try:
        im = Image.open(path).convert("L")
        w, h = im.size
        if w < 1280:
            sc = 1280 / max(w, 1)
            im = im.resize((int(w * sc), int(h * sc)), Image.Resampling.LANCZOS)
        im = ImageOps.autocontrast(im)
        text = pytesseract.image_to_string(im, config="--psm 6 -c tessedit_num_threads=1") or ""
        kind = classify(text)
        del text
        return kind
    except Exception:
        return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--memo", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--fps", default="1")
    args = ap.parse_args()
    video = Path(args.video)
    memo = str(args.memo).zfill(3)
    def emit(line, code):
        print(line)
        if args.out:
            Path(args.out).write_text(line + "\n")
        return code
    if not video.exists():
        return emit(f"SCAN_ERROR memo={memo} reason=missing_video", 1)
    tmp = Path(tempfile.mkdtemp(prefix="idscanf_"))
    try:
        frames_dir = tmp / "frames"
        frames_dir.mkdir()
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video),
             "-vf", f"fps={args.fps},scale=1280:-2", str(frames_dir / "f_%05d.jpg")],
            check=False,
        )
        if r.returncode != 0:
            return emit(f"SCAN_ERROR memo={memo} reason=ffmpeg", 1)
        frames = sorted(frames_dir.glob("f_*.jpg"))
        kind = None
        # Small thread pool; abort on first hold
        with ThreadPoolExecutor(max_workers=4) as ex:
            futs = {ex.submit(scan_frame, fr): fr for fr in frames}
            for fut in as_completed(futs):
                k = fut.result()
                if k:
                    kind = k
                    for f in futs:
                        f.cancel()
                    break
        if kind:
            return emit(f"HOLD memo={memo} class={kind}", 2)
        return emit(f"CLEAN memo={memo}", 0)
    except Exception as e:
        return emit(f"SCAN_ERROR memo={memo} reason={type(e).__name__}", 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

if __name__ == "__main__":
    sys.exit(main())
