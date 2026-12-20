"""Shared helpers for the id-photo-studio scripts.

Every script works inside one *work directory* (``--work DIR``) that lives outside the
repository. Known files in it:

    source-crop.png        upright square crop of the camera photo (prep_source.py)
    source-crop.json       where that crop sits in the original photo
    subject-mask.png       Vision subject mask of source-crop.png
    landmarks.json         Vision face landmarks of the composite
    ai-base.png            AI edit: clothes + background (ai_edit.py, preset "outfit")
    layers/                one PNG per Photoshop layer + layers.json manifest
    composite.png          original face/hair over the aligned AI base (composite.py)
    preview.png            numpy render of every layer (retouch.py)
    flat.png               Photoshop's flattened render of the PSD (build_psd.py)
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

REPO = Path(__file__).resolve().parent.parent
VISION_BIN = REPO / "scripts" / "vision" / "bin"


def work_dir(path: str, layers: bool = True) -> Path:
    """Resolve a work/output directory and refuse one inside the repository (photos never go in git)."""
    w = Path(path).expanduser().resolve()
    if w == REPO or REPO in w.parents:
        sys.exit(f"refusing folder inside the repository: {w}\n"
                 "personal photos never live in this repo; use a folder elsewhere.")
    w.mkdir(parents=True, exist_ok=True)
    if layers:
        (w / "layers").mkdir(exist_ok=True)
    return w


def vision_tool(name: str) -> Path:
    tool = VISION_BIN / name
    if not tool.exists():
        sys.exit(f"missing {tool}; run scripts/vision/build.sh first")
    return tool


def subject_mask(image: Path, out: Path) -> np.ndarray:
    """Run the Vision subject-mask helper and return the mask as float32 0..1."""
    r = subprocess.run([str(vision_tool("fgmask")), str(image), str(out)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"fgmask failed ({r.returncode}): {r.stdout.strip()} {r.stderr.strip()}")
    return cv2.imread(str(out), cv2.IMREAD_GRAYSCALE).astype(np.float32) / 255


def face_landmarks(image: Path, out: Path | None = None) -> dict[str, np.ndarray]:
    """Run the Vision landmark helper; refuse when no face is found (never guess a face)."""
    r = subprocess.run([str(vision_tool("landmarks")), str(image)], capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"no face found in {image.name}: landmarks exited {r.returncode}")
    data = json.loads(r.stdout)
    if out:
        out.write_text(json.dumps(data))
    return {k: np.array(v, np.float32) for k, v in data.items()}


def load_landmarks(path: Path) -> dict[str, np.ndarray]:
    return {k: np.array(v, np.float32) for k, v in json.loads(path.read_text()).items()}


def u8(img: np.ndarray) -> np.ndarray:
    return np.clip(img, 0, 255).astype(np.uint8)


def norm_blur(img: np.ndarray, mask: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian blur that only averages pixels inside ``mask`` (no colour bleed from outside)."""
    m = mask.astype(np.float32)
    num = cv2.GaussianBlur(img * (m[..., None] if img.ndim == 3 else m), (0, 0), sigma)
    den = cv2.GaussianBlur(m, (0, 0), sigma)
    den = np.maximum(den[..., None] if img.ndim == 3 else den, 1e-4)
    return num / den


def ecc_align(reference: np.ndarray, moving: np.ndarray, window: tuple[int, int, int, int] | None = None,
              blur: float = 3.0) -> tuple[np.ndarray, float]:
    """Affine-align ``moving`` onto ``reference`` (both BGR float, same size) with ECC.

    ``window`` (x0, y0, x1, y1) restricts the fit to a region, e.g. the face. Returns the
    aligned image and the correlation coefficient (above ~0.95 means a good fit).
    """
    ref = cv2.GaussianBlur(cv2.cvtColor(u8(reference), cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), blur)
    mov = cv2.GaussianBlur(cv2.cvtColor(u8(moving), cv2.COLOR_BGR2GRAY).astype(np.float32), (0, 0), blur)
    x0, y0, x1, y1 = window or (0, 0, ref.shape[1], ref.shape[0])
    warp = np.eye(2, 3, dtype=np.float32)
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 300, 1e-6)
    cc, warp = cv2.findTransformECC(ref[y0:y1, x0:x1], mov[y0:y1, x0:x1], warp, cv2.MOTION_AFFINE, crit, None, 5)
    t = np.array([[1, 0, x0], [0, 1, y0], [0, 0, 1]], np.float32)
    full = (t @ np.vstack([warp, [0, 0, 1]]) @ np.linalg.inv(t))[:2]
    h, w = reference.shape[:2]
    aligned = cv2.warpAffine(moving, full, (w, h), flags=cv2.INTER_LANCZOS4 | cv2.WARP_INVERSE_MAP,
                             borderMode=cv2.BORDER_REPLICATE)
    return aligned, float(cc)


def write_layer(work: Path, filename: str, rgb: np.ndarray, alpha: np.ndarray) -> None:
    """Write one RGBA layer PNG (alpha 0..1)."""
    a = np.clip(alpha, 0, 1)
    cv2.imwrite(str(work / "layers" / filename), np.dstack([u8(rgb), u8(a * 255)]))


def update_manifest(work: Path, entries: list[dict]) -> None:
    """Replace manifest entries by file name and keep them sorted (the file prefix is the stack order)."""
    path = work / "layers" / "layers.json"
    current = json.loads(path.read_text()) if path.exists() else []
    names = {e["file"] for e in entries}
    current = [e for e in current if e["file"] not in names] + entries
    current.sort(key=lambda e: e["file"])
    path.write_text(json.dumps(current, indent=2))


def overlay_blend(base: np.ndarray, top: np.ndarray) -> np.ndarray:
    """Photoshop Overlay blend, both 0..255 float."""
    b, t = base / 255, top / 255
    return np.where(b < 0.5, 2 * b * t, 1 - 2 * (1 - b) * (1 - t)) * 255


def render_layers(work: Path) -> np.ndarray:
    """Flatten layers.json the way Photoshop does (normal + overlay), for previews and checks."""
    entries = json.loads((work / "layers" / "layers.json").read_text())
    out = None
    for e in entries:
        img = cv2.imread(str(work / "layers" / e["file"]), cv2.IMREAD_UNCHANGED).astype(np.float32)
        rgb = img[..., :3]
        a = img[..., 3:] / 255 if img.shape[2] == 4 else np.ones(img.shape[:2] + (1,), np.float32)
        a = a * e.get("opacity", 1.0)
        if out is None:
            out = np.full_like(rgb, 255.0)
        top = overlay_blend(out, rgb) if e.get("blend") == "overlay" else rgb
        out = out * (1 - a) + top * a
    return out
