#!/usr/bin/env python3
"""Step 6: cut ID-size crops from the flat render (Photoshop's, or the preview).

Head height is measured from the image itself: crown = top of the kept subject mask,
chin = lowest face-contour landmark. Each preset places the head at its share of the height
and is refused if the crop would leave the frame (shoot or prep a wider source instead).

    crops.py --work DIR --out DIR [--preset 4x6cm --preset 35x45mm ...] [--ppi 600]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import REPO, load_landmarks, work_dir  # noqa: E402


def plan_crop(size: int, crown: float, chin: float, cx: float, ratio_w: float, ratio_h: float,
              head: float, top: float) -> tuple[int, int, int, int]:
    """Crop box for one preset; shrinks the height to fit the frame and refuses a side overflow."""
    head_px = chin - crown
    h = head_px / head
    y0 = max(crown - top * h, 0)
    h = min(h, size - y0)
    w = h * ratio_w / ratio_h
    x0 = cx - w / 2
    box = tuple(int(round(v)) for v in (x0, y0, x0 + w, y0 + h))
    if box[0] < 0 or box[2] > size or box[3] > size:
        raise ValueError(f"crop {box} leaves the {size}px frame")
    return box


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--preset", action="append", help="preset name from data/id-presets.json (default: all)")
    ap.add_argument("--ppi", type=int, default=600)
    a = ap.parse_args()
    work, out = work_dir(a.work), work_dir(a.out, layers=False)
    presets = json.loads((REPO / "data" / "id-presets.json").read_text())["presets"]
    names = a.preset or list(presets)
    src = work / "flat.png" if (work / "flat.png").exists() else work / "preview.png"
    im = Image.open(src).convert("RGB")
    n = im.size[0]
    keep = np.load(work / "keep.npy") > 0.5
    lm = load_landmarks(work / "landmarks.json")
    crown = float(np.where(keep.any(axis=1))[0][0])
    chin = float(lm["faceContour"][:, 1].max())
    eye_y = int((lm["leftPupil"][0][1] + lm["rightPupil"][0][1]) / 2)
    head_cols = np.where(keep[eye_y])[0]          # head outline incl. ears, at eye level
    cx = float(head_cols[0] + head_cols[-1]) / 2
    print(f"source {src.name}: crown {crown:.0f}, chin {chin:.0f}, head {chin - crown:.0f}px, centre x {cx:.0f}")
    im.save(out / "master-square.png")
    im.save(out / "master-square.jpg", quality=97, subsampling=0, dpi=(a.ppi, a.ppi))
    for name in names:
        p = presets[name]
        box = plan_crop(n, crown, chin, cx, p["w_mm"], p["h_mm"], p["head"], p["top"])
        px = (round(p["w_mm"] / 25.4 * a.ppi), round(p["h_mm"] / 25.4 * a.ppi))
        im.crop(box).resize(px, Image.LANCZOS).save(out / f"{name}-{a.ppi}ppi.jpg", quality=97, subsampling=0,
                                                    dpi=(a.ppi, a.ppi))
        print(f"{name:8s} box {box} head {(chin - crown) / (box[3] - box[1]):.0%} -> {px[0]}x{px[1]}")


if __name__ == "__main__":
    main()
