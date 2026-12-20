#!/usr/bin/env python3
"""Privacy gate: no personal photos and no identity data in this public repository.

Scans every file git would commit (tracked, staged and untracked-not-ignored) and fails on:

  photo      any image, RAW, PSD or HEIC file, by extension OR by magic bytes, unless its
             sha256 is listed in .privacy-allow (for a deliberate, non-personal docs asset)
  email      an email address outside example.com/.org and GitHub noreply addresses
  phone      a phone-number-shaped string
  digits     a run of 9+ digits (ID, passport, account or card numbers)
  home-path  an absolute home path naming a real user (/Users/<name>/, /home/<name>/)
  denylist   any string listed in .privacy-denylist (gitignored, one per line: your names,
             emails, account handles); matched case-insensitively

Matched values are never printed, only file:line and the kind. Exit 1 on any finding.
A line can opt out with the marker ``privacy: allow`` (reviewers see it in the diff).

    check_privacy.py            scan the repo
    check_privacy.py --staged   same scan, used by the pre-commit hook
"""
from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".heif", ".psd", ".psb", ".tif", ".tiff", ".cr2", ".cr3",
             ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2", ".webp", ".gif", ".bmp", ".avif", ".jxl"}
MAGIC = [b"\xff\xd8\xff", b"\x89PNG", b"8BPS", b"II*\x00", b"MM\x00*", b"GIF8", b"BM"]
FTYP_BRANDS = (b"heic", b"heix", b"mif1", b"avif", b"crx ")

PATTERNS = {
    "email": re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"),
    "phone": re.compile(r"(?<![\w.])(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w.])"),
    "digits": re.compile(r"(?<![\w.])\d{9,}(?![\w.])"),
    "home-path": re.compile(r"/(?:Users|home)/(?!you\b|your|USER|user\b|me\b|runner\b|<|\$|\{)[A-Za-z0-9._-]+"),
}
EMAIL_OK = re.compile(r"@(?:example\.(?:com|org|net)|users\.noreply\.github\.com)$", re.I)
ALLOW_MARK = "privacy: allow"


def git_files() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-c", "-o", "--exclude-standard", "-z"], cwd=REPO,
                         capture_output=True, check=True).stdout
    return [REPO / p for p in out.decode().split("\0") if p and (REPO / p).is_file()]


def is_photo(path: Path, head: bytes) -> bool:
    if path.suffix.lower() in PHOTO_EXT:
        return True
    if any(head.startswith(m) for m in MAGIC):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    return head[4:8] == b"ftyp" and head[8:12] in FTYP_BRANDS


def load_list(name: str) -> list[str]:
    p = REPO / name
    if not p.exists():
        return []
    return [ln.strip() for ln in p.read_text().splitlines() if ln.strip() and not ln.startswith("#")]


def scan(files: list[Path]) -> list[tuple[str, int, str]]:
    allowed_hashes = set(load_list(".privacy-allow"))
    deny = [d.lower() for d in load_list(".privacy-denylist")]
    findings = []
    for f in files:
        rel = str(f.relative_to(REPO))
        if rel in (".privacy-denylist",):
            continue
        data = f.read_bytes()
        if is_photo(f, data[:16]):
            if hashlib.sha256(data).hexdigest() not in allowed_hashes:
                findings.append((rel, 0, "photo"))
            continue
        if b"\0" in data[:4096]:
            findings.append((rel, 0, "binary (not reviewed)"))
            continue
        for n, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
            if ALLOW_MARK in line:
                continue
            for kind, rx in PATTERNS.items():
                for m in rx.finditer(line):
                    if kind == "email" and EMAIL_OK.search(m.group(0)):
                        continue
                    findings.append((rel, n, kind))
                    break
            low = line.lower()
            if any(d in low for d in deny):
                findings.append((rel, n, "denylist"))
    return findings


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--staged", action="store_true", help="pre-commit mode (same scan)")
    ap.parse_args()
    files = git_files()
    findings = scan(files)
    deny_note = "" if (REPO / ".privacy-denylist").exists() else " (no .privacy-denylist: names not checked)"
    if not findings:
        print(f"privacy gate: {len(files)} files clean{deny_note}")
        return 0
    for rel, n, kind in findings:
        print(f"  {rel}:{n}: {kind}" if n else f"  {rel}: {kind}")
    print(f"privacy gate: {len(findings)} finding(s) in {len(files)} files. Values are not printed.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
