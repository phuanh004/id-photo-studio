#!/usr/bin/env python3
"""Step 4: retouch layers, each one its own Photoshop layer so it can be switched off.

Retouching is limited to temporary things; features and face shape are never reshaped:

    04  heal-box     thin dark lines (a stray hair) inside the given boxes
    05  blemishes    small round red/dark spots inside the face (never nose or ear outlines,
                     no dark-spot healing in the beard zone so stubble stays) + --heal-spot
    06  skin tone    frequency separation on colour only (Lab a/b); shading (L) untouched
    07  lip colour   lip low-frequency colour evened inside the lip outline
    08  AI patch     a region the AI fixed (region_crop.py + ai_edit.py), aligned and blended
                     back through a lower-lip mask only
    09  eye whites   sclera redness reduced, iris excluded
    10  sharpen      high-pass grey layer, Overlay blend, subject only (no halo on white)

    retouch.py --work DIR [--heal-box x0,y0,x1,y1 ...] [--heal-spot x,y,r ...]
               [--tone 0.6] [--lip 0.85] [--eyes 0.5] [--sharpen 2.0]
               [--ai-patch ai-mouth.png --ai-region region-mouth.json]

Coordinates are in source-crop.png pixels. Writes preview.png and debug-spots.png
(green = every healed pixel) so the result can be checked before building the PSD.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import (ecc_align, face_landmarks, norm_blur, overlay_blend,  # noqa: E402
                            render_layers, u8, update_manifest, work_dir, write_layer)


def hull_mask(shape, pts, dilate=0):
    m = np.zeros(shape, np.uint8)
    cv2.fillPoly(m, [cv2.convexHull(pts.astype(np.int32))], 255)
    return cv2.dilate(m, np.ones((dilate, dilate), np.uint8)) if dilate else m


def regrain(healed, reference, shift, strength=0.85, sigma=2.0):
    """Replace the healed area's fine texture with real skin grain from ``shift`` px to the left."""
    tex = reference - cv2.GaussianBlur(reference, (0, 0), sigma)
    return healed - (healed - cv2.GaussianBlur(healed, (0, 0), sigma)) + np.roll(tex, shift, axis=1) * strength


class Stack:
    """Running composite: every layer is applied on top of the result of the layers below."""

    def __init__(self, work: Path, base: np.ndarray):
        self.work, self.base, self.entries = work, base, []

    def add(self, filename, name, rgb, alpha, blend=None):
        alpha = np.clip(alpha, 0, 1)
        write_layer(self.work, filename, rgb, alpha)
        e = {"file": filename, "name": name}
        if blend:
            e["blend"] = blend
        self.entries.append(e)
        if blend == "overlay":
            rgb = overlay_blend(self.base, rgb)
        self.base = self.base * (1 - alpha[..., None]) + rgb * alpha[..., None]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--heal-box", action="append", default=[], help="x0,y0,x1,y1 (stray hair, lint)")
    ap.add_argument("--heal-spot", action="append", default=[], help="x,y,r (one dark mark)")
    ap.add_argument("--no-blemish", action="store_true")
    ap.add_argument("--tone", type=float, default=0.6, help="skin colour evening opacity, 0 = off")
    ap.add_argument("--lip", type=float, default=0.85, help="lip colour evening opacity, 0 = off")
    ap.add_argument("--eyes", type=float, default=0.5, help="sclera redness removed (0..1), 0 = off")
    ap.add_argument("--sharpen", type=float, default=2.0, help="high-pass radius, 0 = off")
    ap.add_argument("--ai-patch", help="AI-fixed region image in the work dir")
    ap.add_argument("--ai-region", help="region json from region_crop.py")
    a = ap.parse_args()
    work = work_dir(a.work)

    comp = cv2.imread(str(work / "composite.png")).astype(np.float32)
    keep = np.load(work / "keep.npy")
    lm = face_landmarks(work / "composite.png", work / "landmarks.json")
    h, w = keep.shape
    shape = (h, w)
    for old in (work / "layers").glob("[01][0-9]-*.png"):
        if old.name[:2] >= "04":
            old.unlink()
    st = Stack(work, comp.copy())
    healed_any = np.zeros(shape, np.uint8)

    # 04 thin dark lines inside the given boxes
    if a.heal_box:
        g = cv2.cvtColor(u8(st.base), cv2.COLOR_BGR2GRAY)
        bh = cv2.morphologyEx(g, cv2.MORPH_BLACKHAT, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))
        m = np.zeros(shape, np.uint8)
        for box in a.heal_box:
            x0, y0, x1, y1 = (int(v) for v in box.split(","))
            m[y0:y1, x0:x1] = (bh[y0:y1, x0:x1] > 9).astype(np.uint8) * 255
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((2, 2), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
        for i in range(1, n):
            if stats[i, cv2.CC_STAT_AREA] < 25:
                m[lab == i] = 0
        m = cv2.dilate(m, np.ones((5, 5), np.uint8))
        healed = cv2.inpaint(u8(st.base), m, 7, cv2.INPAINT_TELEA).astype(np.float32)
        healed = np.where(m[..., None] > 0, regrain(healed, st.base, 110, 0.9, 2.5), healed)
        st.add("04-retouch-heal-boxes.png", "Retouch: stray hair / lint", healed,
               cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 1.2))
        healed_any |= m

    # 05 blemishes
    base = st.base
    ycc = cv2.cvtColor(u8(base), cv2.COLOR_BGR2YCrCb).astype(np.float32)
    skin = ((ycc[..., 1] > 133) & (ycc[..., 1] < 178) & (ycc[..., 2] > 80) & (ycc[..., 2] < 130)
            & (ycc[..., 0] > 75)).astype(np.float32) * (keep > 0.9)
    feat = np.maximum.reduce([hull_mask(shape, lm["leftEye"], 45), hull_mask(shape, lm["rightEye"], 45),
                              hull_mask(shape, lm["leftEyebrow"], 35), hull_mask(shape, lm["rightEyebrow"], 35),
                              hull_mask(shape, lm["outerLips"], 21)])
    skin = cv2.morphologyEx(skin * (feat == 0), cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    spots = np.zeros(shape, np.uint8)
    if not a.no_blemish:
        lips = lm["outerLips"]
        beard = np.zeros(shape, np.uint8)
        bx0, bx1 = lips[:, 0].min() - 90, lips[:, 0].max() + 90
        by0, by1 = lm["nose"][:, 1].max() + 5, lm["faceContour"][:, 1].max() + 10
        cv2.ellipse(beard, (int((bx0 + bx1) / 2), int((by0 + by1) / 2)), (int((bx1 - bx0) / 2), int((by1 - by0) / 2)),
                    0.0, 0.0, 360.0, 255, -1)
        fc = lm["faceContour"]
        top = np.array([[fc[:, 0].min() + 40, lm["leftEyebrow"][:, 1].min() - 70],
                        [fc[:, 0].max() - 40, lm["rightEyebrow"][:, 1].min() - 70]], np.float32)
        zone = hull_mask(shape, np.vstack([fc, top])) // 255
        zone = cv2.erode(zone, np.ones((41, 41), np.uint8))
        zone[hull_mask(shape, lm["nose"], 61) > 0] = 0
        lab_ = cv2.cvtColor(u8(base), cv2.COLOR_BGR2LAB).astype(np.float32)
        red = (lab_[..., 1] - cv2.GaussianBlur(lab_[..., 1], (0, 0), 9)) > 4.5
        dark = (cv2.GaussianBlur(lab_[..., 0], (0, 0), 9) - lab_[..., 0]) > 13
        cand = ((red | (dark & (beard == 0))) & (skin > 0)).astype(np.uint8)
        cand = cv2.morphologyEx(cand, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(cand)
        for i in range(1, n):
            ar, bw, bh_ = stats[i, cv2.CC_STAT_AREA], stats[i, cv2.CC_STAT_WIDTH], stats[i, cv2.CC_STAT_HEIGHT]
            if 12 <= ar <= 700 and max(bw, bh_) <= 3 * min(bw, bh_) and ar >= 0.35 * bw * bh_:
                c = lab == i
                if zone[c].mean() > 0.99:
                    spots[c] = 1
        for spot in a.heal_spot:
            x, y, r = (int(v) for v in spot.split(","))
            circ = cv2.circle(np.zeros(shape, np.uint8), (x, y), r, 1, -1) > 0
            spots[circ & ((cv2.GaussianBlur(lab_[..., 0], (0, 0), 9) - lab_[..., 0]) > 8)] = 1
    elif a.heal_spot:
        sys.exit("--heal-spot needs blemish healing on (drop --no-blemish)")
    if spots.any():
        sm = cv2.dilate(spots, np.ones((7, 7), np.uint8)) * 255
        healed = cv2.inpaint(u8(base), sm, 6, cv2.INPAINT_TELEA).astype(np.float32)
        healed = regrain(healed, base, 40)
        st.add("05-retouch-blemishes.png", "Retouch: blemishes", healed,
               cv2.GaussianBlur(sm.astype(np.float32) / 255, (0, 0), 1.5))
        healed_any |= sm
        print(f"blemishes: healed {int((sm > 0).sum())} px")

    # 06 skin tone: colour only
    if a.tone > 0:
        labf = cv2.cvtColor(u8(st.base), cv2.COLOR_BGR2LAB).astype(np.float32)
        ab = labf[..., 1:]
        ab_low = cv2.GaussianBlur(ab, (0, 0), 6)
        labf[..., 1:] = ab - ab_low + norm_blur(ab_low, skin, 18)
        st.add("06-retouch-skin-tone.png", f"Retouch: skin tone even (colour only, {a.tone:.0%})",
               cv2.cvtColor(u8(labf), cv2.COLOR_LAB2BGR).astype(np.float32),
               cv2.GaussianBlur(skin, (0, 0), 4) * a.tone)

    # 07 lip colour
    lipm = cv2.erode(hull_mask(shape, lm["outerLips"]).astype(np.float32) / 255, np.ones((5, 5), np.uint8))
    if a.lip > 0:
        low = cv2.GaussianBlur(st.base, (0, 0), 8)
        st.add("07-retouch-lip-colour.png", "Retouch: lip colour even", norm_blur(low, lipm, 30) + st.base - low,
               cv2.GaussianBlur(lipm, (0, 0), 4) * a.lip)

    # 08 AI patch, lower-lip mask
    if a.ai_patch:
        reg = json.loads((work / a.ai_region).read_text())
        x0, y0, s = reg["x0"], reg["y0"], reg["size"]
        src = cv2.imread(str(work / f"region-{Path(a.ai_region).stem.split('-', 1)[1]}.png")).astype(np.float32)
        gen = cv2.resize(cv2.imread(str(work / a.ai_patch)), (s, s), interpolation=cv2.INTER_AREA).astype(np.float32)
        gen, cc = ecc_align(src, gen)
        print(f"AI patch aligned: ECC {cc:.4f}")
        if cc < 0.95:
            sys.exit(f"refusing AI patch: alignment {cc:.3f} < 0.95")
        full = st.base.copy()
        full[y0:y0 + s, x0:x0 + s] = gen
        ol, il = lm["outerLips"], lm["innerLips"]
        mid = float(il[:, 1].mean())
        m = hull_mask(shape, ol)
        m[:int(mid) - 4] = 0
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (31, 31)))
        cv2.ellipse(m, (int(ol[:, 0].max() - 40), int(mid + 22)), (70, 40), 0.0, 0.0, 360.0, 255, -1)
        cv2.ellipse(m, (int(ol[:, 0].min() + 40), int(mid + 22)), (70, 40), 0.0, 0.0, 360.0, 255, -1)
        st.add("08-ai-patch-lower-lip.png", "Retouch: lip blemish healed (AI, masked)", full,
               cv2.GaussianBlur(m.astype(np.float32) / 255, (0, 0), 7))

    # 09 eye whites
    if a.eyes > 0:
        eyes = np.maximum(hull_mask(shape, lm["leftEye"]), hull_mask(shape, lm["rightEye"])).astype(np.float32) / 255
        iris = np.zeros(shape, np.float32)
        r = int(np.ptp(lm["leftEye"][:, 0]) * 0.27)
        for p in ("leftPupil", "rightPupil"):
            cv2.circle(iris, tuple(int(v) for v in lm[p][0]), r, 1, -1)
        labf = cv2.cvtColor(u8(st.base), cv2.COLOR_BGR2LAB).astype(np.float32)
        labf[..., 1] = 128 + (labf[..., 1] - 128) * (1 - a.eyes)
        labf[..., 0] += 4
        st.add("09-retouch-eye-whites.png", f"Retouch: eye whites (redness -{a.eyes:.0%})",
               cv2.cvtColor(u8(labf), cv2.COLOR_LAB2BGR).astype(np.float32),
               cv2.GaussianBlur(np.clip(eyes - iris, 0, 1), (0, 0), 2) * 0.8)

    # 10 sharpen
    if a.sharpen > 0:
        hp = st.base - cv2.GaussianBlur(st.base, (0, 0), a.sharpen)
        grey = cv2.cvtColor(np.clip(hp, -128, 127), cv2.COLOR_BGR2GRAY) + 128
        st.add("10-sharpen-highpass.png", f"Sharpen: high-pass r{a.sharpen} (Overlay)",
               np.dstack([grey] * 3), np.clip(cv2.erode(keep, np.ones((5, 5), np.uint8)), 0, 1), blend="overlay")

    manifest = work / "layers" / "layers.json"
    kept = [e for e in json.loads(manifest.read_text()) if e["file"][:2] < "04"]
    manifest.write_text(json.dumps(kept, indent=2))
    update_manifest(work, st.entries)
    preview = render_layers(work)
    cv2.imwrite(str(work / "preview.png"), u8(preview))
    dbg = u8(preview)
    dbg[healed_any > 0] = (0, 255, 0)
    cv2.imwrite(str(work / "debug-spots.png"), dbg)
    print(f"wrote {len(st.entries)} retouch layers, preview.png and debug-spots.png")


if __name__ == "__main__":
    main()
