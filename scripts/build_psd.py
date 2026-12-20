#!/usr/bin/env python3
"""Step 5: build the layered PSD in Photoshop from layers/layers.json, and export its flat render.

Photoshop is driven through ``osascript ... do javascript`` (ExtendScript). Each layer PNG is
opened and duplicated into one document, so partial (transparent) layers keep their position.
The flat render is then compared with the numpy preview: a mean difference above 1 level means
Photoshop and the preview disagree, and the run fails.

    build_psd.py --work DIR --out DIR [--app "Adobe Photoshop 2026"] [--ppi 600]
"""
from __future__ import annotations

import argparse
import glob
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from idphoto_common import render_layers, work_dir  # noqa: E402

JSX = r"""
app.displayDialogs = DialogModes.NO;
app.preferences.rulerUnits = Units.PIXELS;
var spec = %(spec)s;
var doc = app.documents.add(%(w)d, %(h)d, %(ppi)d, "id-photo-master", NewDocumentMode.RGB, DocumentFill.TRANSPARENT);
var blank = doc.layers[0];
for (var i = 0; i < spec.length; i++) {
  var src = app.open(new File(spec[i].path));
  if (src.layers.length > 1) src.flatten();
  var lay = src.layers[0];
  if (lay.isBackgroundLayer) lay.isBackgroundLayer = false;
  var d = lay.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
  src.close(SaveOptions.DONOTSAVECHANGES);
  app.activeDocument = doc;
  d.name = spec[i].name;
  if (spec[i].blend == "overlay") d.blendMode = BlendMode.OVERLAY;
  if (spec[i].opacity) d.opacity = spec[i].opacity;
}
blank.remove();
var psd = new PhotoshopSaveOptions(); psd.layers = true; psd.embedColorProfile = true;
doc.saveAs(new File(%(psd)s), psd, true);
var flat = doc.duplicate("flat", true);
var png = new PNGSaveOptions(); png.compression = 6;
flat.saveAs(new File(%(flat)s), png, true);
flat.close(SaveOptions.DONOTSAVECHANGES);
doc.close(SaveOptions.DONOTSAVECHANGES);
"layers=" + spec.length;
"""


def find_photoshop(name: str | None) -> str:
    if name:
        return name
    apps = sorted(glob.glob("/Applications/Adobe Photoshop*/Adobe Photoshop*.app") +
                  glob.glob("/Applications/Adobe Photoshop*.app"))
    if not apps:
        sys.exit("Adobe Photoshop not found in /Applications; pass --app")
    return Path(apps[-1]).stem


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--work", required=True)
    ap.add_argument("--out", required=True, help="folder for the PSD (outside the repo)")
    ap.add_argument("--app", help='Photoshop application name, e.g. "Adobe Photoshop 2026"')
    ap.add_argument("--ppi", type=int, default=600)
    ap.add_argument("--name", default="id-photo-master-layered.psd")
    a = ap.parse_args()
    work = work_dir(a.work)
    out = work_dir(a.out, layers=False)
    entries = json.loads((work / "layers" / "layers.json").read_text())
    h, w = cv2.imread(str(work / "layers" / entries[0]["file"]), cv2.IMREAD_UNCHANGED).shape[:2]
    spec = [{"path": str(work / "layers" / e["file"]), "name": e["name"], "blend": e.get("blend", ""),
             "opacity": int(round(100 * e["opacity"])) if "opacity" in e else 0} for e in entries]
    psd, flat = out / a.name, work / "flat.png"
    for p in (psd, flat):
        p.unlink(missing_ok=True)
    jsx = work / "build_psd.jsx"
    jsx.write_text(JSX % {"spec": json.dumps(spec), "w": w, "h": h, "ppi": a.ppi,
                          "psd": json.dumps(str(psd)), "flat": json.dumps(str(flat))})
    app = find_photoshop(a.app)
    r = subprocess.run(["osascript", "-e", f'tell application "{app}" to do javascript file (POSIX file "{jsx}")'],
                       capture_output=True, text=True)
    print(f"{app}: {r.stdout.strip()} {r.stderr.strip()}")
    if not psd.exists() or not flat.exists():
        sys.exit("Photoshop did not write the PSD and flat render")
    diff = np.abs(cv2.imread(str(flat)).astype(np.float32) - render_layers(work)).mean()
    print(f"wrote {psd} ({psd.stat().st_size // 1024} KiB); flat vs preview mean diff {diff:.2f}")
    if diff > 1.0:
        sys.exit("refusing: Photoshop's render differs from the preview; check blend modes and layer order")


if __name__ == "__main__":
    main()
