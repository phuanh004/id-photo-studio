#!/usr/bin/env python3
"""Step 1: make an upright square head-and-shoulders crop of the camera photo.

The EXIF orientation is applied to the pixels (AI image tools have been seen to ignore it),
and the crop is written as lossless PNG. With no ``--box`` the crop is placed automatically from
Vision: the subject mask gives the crown, the landmarks give the chin and the face centre.

    prep_source.py PHOTO --work DIR [--box x0,y0,x1,y1] [--head-frac 0.46]
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import face_landmarks, subject_mask, work_dir  # noqa: E402


def auto_box(upright: Path, size: tuple[int, int], head_frac: float, top_frac: float) -> tuple[int, int, int, int]:
    """Square crop where the head (crown to chin) fills ``head_frac`` of the side."""
    with tempfile.TemporaryDirectory() as tmp:
        mask = subject_mask(upright, Path(tmp) / "m.png")
        lm = face_landmarks(upright)
    chin = float(lm["faceContour"][:, 1].max())
    fx0, fx1 = lm["faceBox"][0][0], lm["faceBox"][1][0]
    cx = (fx0 + fx1) / 2
    cols = mask[:, int(fx0):int(fx1)] > 0.5
    rows = np.where(cols.any(axis=1))[0]
    if rows.size == 0:
        sys.exit("refusing: subject mask is empty above the face; pass --box by hand")
    crown = float(rows[0])
    side = (chin - crown) / head_frac
    w, h = size
    side = min(side, w, h)
    x0 = int(round(min(max(cx - side / 2, 0), w - side)))
    y0 = int(round(min(max(crown - top_frac * side, 0), h - side)))
    return x0, y0, x0 + int(side), y0 + int(side)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photo")
    ap.add_argument("--work", required=True)
    ap.add_argument("--box", help="manual crop x0,y0,x1,y1 in upright pixels (square recommended)")
    ap.add_argument("--head-frac", type=float, default=0.46, help="head height / crop side (auto mode)")
    ap.add_argument("--top-frac", type=float, default=0.20, help="space above the crown / crop side")
    a = ap.parse_args()
    work = work_dir(a.work)

    img = Image.open(a.photo)
    orientation = img.getexif().get(0x0112, 1)
    upright = ImageOps.exif_transpose(img).convert("RGB")
    up_path = work / "source-upright.png"
    upright.save(up_path)
    box = tuple(int(v) for v in a.box.split(",")) if a.box else auto_box(up_path, upright.size, a.head_frac, a.top_frac)
    crop = upright.crop(box)
    crop.save(work / "source-crop.png")
    (work / "source-crop.json").write_text(json.dumps(
        {"photo": Path(a.photo).name, "exif_orientation": orientation, "upright_size": upright.size, "box": box}))
    print(f"orientation {orientation} -> upright {upright.size}; crop {box} -> {crop.size}")
    subject_mask(work / "source-crop.png", work / "subject-mask.png")
    print(f"wrote {work / 'source-crop.png'} and subject-mask.png")


if __name__ == "__main__":
    main()
