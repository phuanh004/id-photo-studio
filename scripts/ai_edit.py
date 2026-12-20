#!/usr/bin/env python3
"""AI step: one image edit through Codex CLI's built-in ``$imagegen`` skill.

Dry run by default: prints the prompt, the argv and whose ChatGPT account the edit bills.
``--confirm`` spends exactly one Codex turn. The result is tri-state and is read off the
file bytes, never off ``codex exec``'s exit code (it exits 0 whether or not an image exists):

    exit 0  ok       a PNG/JPEG that decodes landed at --out
    exit 1  refused  nothing was spent (bad input, dry run refused, codex missing)
    exit 2  unknown  the turn ran but no verified image is at --out; check
                     $CODEX_HOME/generated_images by hand and do NOT simply re-run

Presets keep the identity-safe wording in one place:

    outfit     dress the person in a plain white collared shirt on a flat white background
    lip-heal   heal a temporary lip blemish (cold sore) on a close-up crop

    ai_edit.py --preset outfit --ref WORK/source-crop.png --out WORK/ai-base.png
    ai_edit.py --preset lip-heal --ref WORK/region-mouth.png --out WORK/ai-mouth.png --confirm
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image

PRESETS = {
    "outfit": (
        "Edit the attached photo of this person: dress them in a plain, crisp white button-up shirt "
        "with a neat pointed collar, top button open, fitting naturally on the shoulders, and replace "
        "the whole background with plain flat pure white. Keep the face, hair, ears, neck, head pose, "
        "expression, skin tone and the camera framing exactly as in the photo. Same square framing as "
        "the source. Do not retouch, slim, smooth or reshape the face. No jacket, tie, pattern, logo or text."
    ),
    "lip-heal": (
        "Photo retouch of the attached close-up: remove the cold sore on the lower lip (the lighter, "
        "swollen patch) so the lip looks healthy, evenly coloured and naturally textured, matching the "
        "rest of the lips. Change nothing else: keep the skin, stubble, nose, lighting, framing, size and "
        "position exactly the same. No lipstick, makeup or smoothing."
    ),
}


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex"))


def account_label() -> str:
    """Whose ChatGPT plan the turn bills, read from the cached id_token claims (masked)."""
    try:
        tok = json.loads((codex_home() / "auth.json").read_text())["tokens"]["id_token"]
        payload = tok.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        email = claims.get("email", "")
        plan = claims.get("https://api.openai.com/auth", {}).get("chatgpt_plan_type", "?")
        local, _, domain = email.partition("@")
        return f"{local[:1]}***@{domain} (plan {plan})" if email else "? (NOT READ)"
    except Exception:
        return "? (NOT READ)"


def verify_image(path: Path) -> tuple[bool, str]:
    if not path.exists() or path.stat().st_size == 0:
        return False, "missing or empty"
    head = path.read_bytes()[:8]
    if not (head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff")):
        return False, "not a PNG or JPEG signature"
    try:
        with Image.open(path) as im:
            im.load()
            return True, f"{im.size[0]}x{im.size[1]} {im.mode}"
    except Exception as e:  # noqa: BLE001 - any decode failure means not ok
        return False, f"decode failed: {e}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", required=True, help="image to edit (upright PNG/JPEG)")
    ap.add_argument("--out", required=True, help="where the edited PNG must land")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--preset", choices=sorted(PRESETS))
    g.add_argument("--brief", help="custom edit instruction (no names, numbers or other identity data)")
    ap.add_argument("--model", default=None, help="Codex agent model (default: your config.toml)")
    ap.add_argument("--reasoning", default="high", choices=["medium", "high", "xhigh"])
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--confirm", action="store_true", help="spend one Codex turn")
    a = ap.parse_args()

    ref, out = Path(a.ref).expanduser().resolve(), Path(a.out).expanduser().resolve()
    ok, info = verify_image(ref)
    if not ok:
        print(f"REFUSED: reference {ref.name}: {info}")
        return 1
    with Image.open(ref) as im:
        if im.getexif().get(0x0112, 1) not in (1, None):
            print("REFUSED: reference carries an EXIF rotation; run prep_source.py to bake it in")
            return 1
    if out.exists():
        print(f"REFUSED: {out} exists; nothing is overwritten (move it or pick another --out)")
        return 1
    codex = shutil.which("codex")
    if not codex:
        print("REFUSED: codex CLI not found on PATH")
        return 1

    brief = PRESETS[a.preset] if a.preset else a.brief
    prompt = (f"Use $imagegen skill to edit the attached image. {brief}\n\n"
              f"Save the final edited image as a PNG at exactly this path: {out}\n"
              "Do not create any other files. Reply with the saved path only.")
    argv = [codex, "exec", "-C", str(out.parent), "-s", "workspace-write", "--skip-git-repo-check",
            "--color", "never", "-c", f"model_reasoning_effort={a.reasoning}"]
    if a.model:
        argv += ["-m", a.model]
    argv += ["-i", str(ref), "--", prompt]

    print(f"account : {account_label()}  <- this ChatGPT plan pays for the turn")
    print(f"ref     : {ref}  ({info})")
    print(f"out     : {out}")
    print(f"argv    : {' '.join(argv[:-1])} <prompt {len(prompt)} chars>")
    if not a.confirm:
        print("\nDRY RUN: nothing sent. Re-run with --confirm to spend one Codex turn.")
        return 0

    out.parent.mkdir(parents=True, exist_ok=True)
    gen_dir = codex_home() / "generated_images"
    started = time.time()
    log = out.with_suffix(".codex.log")
    try:
        with log.open("w") as fh:
            subprocess.run(argv, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=a.timeout)
    except subprocess.TimeoutExpired:
        print(f"UNKNOWN: codex timed out after {a.timeout}s; see {log}")
        return 2

    ok, info = verify_image(out)
    if ok:
        print(f"OK: {out} ({info}) in {time.time() - started:.0f}s")
        return 0
    fresh = [p for p in gen_dir.rglob("*") if p.is_file() and p.stat().st_mtime >= started] if gen_dir.exists() else []
    print(f"UNKNOWN: no verified image at {out} ({info}). Log: {log}")
    for p in fresh:
        print(f"  new file in generated_images: {p}")
    print("Check those by hand; copy one to --out if it is right. Do not re-run blindly.")
    return 2


if __name__ == "__main__":
    sys.exit(main())
