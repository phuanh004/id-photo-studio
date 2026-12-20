#!/usr/bin/env python3
"""Cut a square region around a face feature, to send to the AI for a local fix.

Only the crop is sent, and only a masked part of the AI result is blended back (retouch.py
``--ai-patch``), so the rest of the face stays camera pixels.

    region_crop.py --work DIR --region mouth [--size 640]

Writes region-<name>.png and region-<name>.json (crop origin) in the work dir.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import face_landmarks, load_landmarks, work_dir  # noqa: E402

REGIONS = {"mouth": ["outerLips"], "eyes": ["leftEye", "rightEye"], "nose": ["nose"]}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--region", choices=sorted(REGIONS), required=True)
    ap.add_argument("--size", type=int, default=640)
    a = ap.parse_args()
    work = work_dir(a.work)
    img_path = work / "composite.png"
    lm_path = work / "landmarks.json"
    lm = load_landmarks(lm_path) if lm_path.exists() else face_landmarks(img_path, lm_path)
    img = cv2.imread(str(img_path))
    import numpy as np
    pts = np.vstack([lm[k] for k in REGIONS[a.region]])
    cx, cy = pts.mean(0)
    s = a.size
    x0 = int(min(max(cx - s / 2, 0), img.shape[1] - s))
    y0 = int(min(max(cy - s / 2, 0), img.shape[0] - s))
    out = work / f"region-{a.region}.png"
    cv2.imwrite(str(out), img[y0:y0 + s, x0:x0 + s])
    (work / f"region-{a.region}.json").write_text(json.dumps({"x0": x0, "y0": y0, "size": s}))
    print(f"wrote {out} (origin {x0},{y0}, {s}px)")


if __name__ == "__main__":
    main()
