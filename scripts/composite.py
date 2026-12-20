#!/usr/bin/env python3
"""Step 3: put the camera's own face and hair back over the AI outfit/background.

The AI edit redraws the whole frame at about 1.6 MP, face included. This step keeps only the
AI clothes and background: it aligns the AI frame onto the source crop (ECC, affine, fitted on
the face), and composites the original pixels wherever the subject is skin or hair.

* Background wall colour is removed from soft hair edges (colour decontamination).
* One global gain maps the background wall to near-white. No local change touches the face.
* The original subject stops where the AI drew the shirt (bright, low-saturation pixels below
  the jaw) so no bare skin shows through the collar.

    composite.py --work DIR [--wall x0,y0,x1,y1 ...] [--white 236]

Writes layers 01-03, composite.png, keep-mask.png and keep.npy.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import (ecc_align, u8, update_manifest, work_dir,  # noqa: E402
                            write_layer)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--ai", default="ai-base.png", help="AI edit inside the work dir")
    ap.add_argument("--wall", action="append",
                    help="background sample box x0,y0,x1,y1 for the white balance (repeatable); "
                         "default: the two top corners")
    ap.add_argument("--white", type=float, default=236.0, help="level the wall is mapped to")
    ap.add_argument("--min-cc", type=float, default=0.90, help="refuse an alignment below this")
    a = ap.parse_args()
    work = work_dir(a.work)

    src = cv2.imread(str(work / "source-crop.png")).astype(np.float32)
    mask = cv2.imread(str(work / "subject-mask.png"), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255
    ai_raw = cv2.imread(str(work / a.ai))
    if ai_raw is None:
        sys.exit(f"missing {work / a.ai}; run ai_edit.py --preset outfit first")
    h, w = src.shape[:2]
    ai = cv2.resize(ai_raw, (w, h), interpolation=cv2.INTER_LANCZOS4).astype(np.float32)

    window = (int(.28 * w), int(.15 * h), int(.72 * w), int(.62 * h))
    ai, cc = ecc_align(src, ai, window)
    print(f"AI frame aligned: ECC {cc:.4f}")
    if cc < a.min_cc:
        sys.exit(f"refusing: alignment {cc:.3f} < {a.min_cc}; the AI edit moved the person. "
                 "Re-run the AI step instead of compositing a mismatched face.")

    if a.wall:
        boxes = [tuple(int(v) for v in b.split(",")) for b in a.wall]
        wall = np.concatenate([src[y0:y1, x0:x1].reshape(-1, 3) for x0, y0, x1, y1 in boxes]).mean(0)
    else:
        # Background = outside the subject, upper half, near-neutral (skips doors, furniture, wood).
        src_hsv = cv2.cvtColor(u8(src), cv2.COLOR_BGR2HSV)
        bgsel = (cv2.dilate(mask, np.ones((61, 61), np.uint8)) < 0.02) & (src_hsv[..., 1] < 25)
        bgsel[h // 2:] = False
        if bgsel.sum() < 5000:
            sys.exit("refusing: no neutral background found for the white balance; pass --wall boxes")
        wall = np.median(src[bgsel], axis=0)
    gain = a.white / wall
    print(f"wall BGR {np.round(wall, 1).tolist()} -> gain {np.round(gain, 3).tolist()}")

    # Foreground colour with the wall removed from semi-transparent edge pixels.
    bg = cv2.GaussianBlur(src * (1 - mask[..., None]), (0, 0), 25) / np.maximum(
        cv2.GaussianBlur(1 - mask, (0, 0), 25)[..., None], 1e-3)
    al = mask[..., None]
    fg = np.where(al > 0.05, (src - (1 - al) * bg) / np.maximum(al, 0.05), src)
    fg = np.clip(fg * gain, 0, 255)

    hsv = cv2.cvtColor(u8(ai), cv2.COLOR_BGR2HSV).astype(np.float32)
    yy = np.arange(h)[:, None] * np.ones((1, w))
    shirt = ((hsv[..., 2] > 185) & (hsv[..., 1] < 40) & (yy > 0.62 * h)).astype(np.uint8)
    shirt = cv2.morphologyEx(shirt, cv2.MORPH_CLOSE, np.ones((25, 25), np.uint8))
    shirt = cv2.dilate(shirt, np.ones((9, 9), np.uint8)).astype(np.float32)
    skin_hair = (((hsv[..., 1] > 38) & (hsv[..., 2] > 60)) | (hsv[..., 2] < 110)).astype(np.uint8)
    skin_hair = cv2.morphologyEx(skin_hair, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    skin_hair = cv2.morphologyEx(skin_hair, cv2.MORPH_CLOSE, np.ones((31, 31), np.uint8))
    skin_hair = cv2.erode(skin_hair, np.ones((7, 7), np.uint8)).astype(np.float32)

    keep = mask * (1 - shirt)
    keep = np.where(yy > 0.60 * h, keep * skin_hair, keep)
    keep[int(0.86 * h):] = 0
    keep = np.clip(cv2.GaussianBlur(keep, (0, 0), 3), 0, 1)

    comp = keep[..., None] * fg + (1 - keep[..., None]) * ai
    cv2.imwrite(str(work / "composite.png"), u8(comp))
    cv2.imwrite(str(work / "keep-mask.png"), u8(keep * 255))
    np.save(work / "keep.npy", keep)
    write_layer(work, "01-white-background.png", np.full_like(src, 255), np.ones((h, w)))
    write_layer(work, "02-ai-outfit-background.png", ai, np.ones((h, w)))
    write_layer(work, "03-original-subject.png", fg, keep)
    update_manifest(work, [
        {"file": "01-white-background.png", "name": "Background white"},
        {"file": "02-ai-outfit-background.png", "name": "AI outfit + background"},
        {"file": "03-original-subject.png", "name": "Original face + hair (camera pixels)"},
    ])
    print(f"wrote {work / 'composite.png'} and layers 01-03")


if __name__ == "__main__":
    main()
