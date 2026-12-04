#!/usr/bin/env python3
"""Scan a memo video for SSN-like, card, or similar ID patterns in frames.
Exit 0 = clean, 2 = HOLD, 1 = error.
Never prints or writes the matched number; only a pattern class and memo id.
Usage: prepost_id_scan.py --video PATH --memo NNN [--out FILE]
"""
import argparse, os, re, subprocess, sys, tempfile, shutil
from pathlib import Path

try:
    import pytesseract
    from PIL import Image, ImageOps, ImageFilter
except Exception as e:
    print("SCAN_ERROR memo=? reason=ocr_imports", file=sys.stderr)
    sys.exit(1)

# Pattern classes. Matches are tested then discarded; never emitted.
SSN_DASH = re.compile(r"\b\d{3}[\-–—]\d{2}[\-–—]\d{4}\b")
SSN_SPACE = re.compile(r"\b\d{3}[ \u00A0]\d{2}[ \u00A0]\d{4}\b")
# ITIN often 9xx-xx-xxxx
ITIN_DASH = re.compile(r"\b9\d{2}[\-–—]\d{2}[\-–—]\d{4}\b")
# Credit/debit: 13-19 digits with optional spaces/dashes, Luhn-checked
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

def classify(text: str) -> str | None:
    # Check specific ID forms first. Do not keep the match text.
    if SSN_DASH.search(text) or ITIN_DASH.search(text):
        return "ssn_or_itin_dashed"
    if SSN_SPACE.search(text):
        return "ssn_spaced"
    for m in CARD_GROUPED.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        # avoid treating dashed SSNs already caught; 9-digit is not a card
        if 13 <= len(digits) <= 19 and luhn_ok(digits):
            return "card_number"
    return None

def preprocess(img: Image.Image) -> list:
    """Return a few variants to improve OCR, without saving number-bearing text."""
    variants = []
    base = img.convert("L")
    # upscale small frames
    w, h = base.size
    if w < 1280:
        scale = 1280 / max(w, 1)
        base = base.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    variants.append(base)
    variants.append(ImageOps.autocontrast(base))
    variants.append(ImageOps.autocontrast(base.point(lambda p: 255 if p > 160 else 0)))
    variants.append(ImageOps.invert(ImageOps.autocontrast(base)))
    return variants

def ocr_image(path: Path) -> str:
    try:
        img = Image.open(path)
    except Exception:
        return ""
    chunks = []
    for im in preprocess(img):
        try:
            chunks.append(pytesseract.image_to_string(im, config="--psm 6") or "")
            chunks.append(pytesseract.image_to_string(im, config="--psm 11") or "")
        except Exception:
            continue
    return "\n".join(chunks)

def extract_frames(video: Path, dest: Path, fps: str = "2") -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    # 2 fps, jpeg, scale width 1280 for readability
    cmd = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(video),
        "-vf", f"fps={fps},scale=1280:-2",
        str(dest / "f_%05d.jpg"),
    ]
    subprocess.run(cmd, check=True)
    return sorted(dest.glob("f_*.jpg"))

def scan_video(video: Path) -> str | None:
    tmp = Path(tempfile.mkdtemp(prefix="idscan_"))
    try:
        frames = extract_frames(video, tmp / "frames")
        for fr in frames:
            text = ocr_image(fr)
            kind = classify(text)
            # drop text immediately
            del text
            if kind:
                return kind
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--memo", required=True)
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    video = Path(args.video)
    memo = str(args.memo).zfill(3)
    if not video.exists():
        line = f"SCAN_ERROR memo={memo} reason=missing_video"
        print(line)
        if args.out:
            Path(args.out).write_text(line + "\n")
        return 1
    try:
        kind = scan_video(video)
    except Exception as e:
        # do not include raw exception text if it could echo a number from a path? paths are fine.
        line = f"SCAN_ERROR memo={memo} reason={type(e).__name__}"
        print(line)
        if args.out:
            Path(args.out).write_text(line + "\n")
        return 1
    if kind:
        line = f"HOLD memo={memo} class={kind}"
        print(line)
        if args.out:
            Path(args.out).write_text(line + "\n")
        return 2
    line = f"CLEAN memo={memo}"
    print(line)
    if args.out:
        Path(args.out).write_text(line + "\n")
    return 0

if __name__ == "__main__":
    sys.exit(main())
