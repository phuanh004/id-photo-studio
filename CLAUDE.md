# CLAUDE.md

Guidance for coding agents (Claude Code, Codex and others) working in this repository.
`AGENTS.md` is a byte-identical copy; when you edit one, copy it over the other.

## What this is

A playbook and scripts for making passport and ID photos from an ordinary photo: AI for the
clothes and background, the camera's own pixels for the face, deterministic retouch layers, a
layered PSD built in Photoshop, and crops for each ID size. `README.md` is the playbook, so read
it before running anything.

## Hard rules

1. **No photos in the repo, ever.** Work and output folders live outside it; `work_dir()`
   refuses a path inside the repo. Never add an image, RAW, PSD or HEIC file, and never paste a
   personal photo into an issue or a PR.
2. **The privacy gate must pass.** Run `python3 scripts/check_privacy.py` before every commit;
   the pre-commit hook and CI run it too. Never weaken a detector to get a commit through.
   `privacy: allow` on a line is for clear false positives only, and reviewers will see it.
3. **No identity data in code, docs, prompts or tests.** No names, emails, document numbers,
   phone numbers or real home paths. Tests build sample values at run time.
4. **The AI never supplies the face.** AI output is used for clothes and background
   (`composite.py`), or for one small masked region (`retouch.py --ai-patch`). The face, eyes,
   nose and hair come from the source photo.
5. **AI edits are dry-run first and tri-state.** `ai_edit.py` spends a turn only with
   `--confirm`, prints whose ChatGPT plan pays, and returns 0 ok / 1 refused / 2 unknown, read
   off the image bytes. Never re-run an `unknown` automatically. Never overwrite an existing
   output.
6. **Retouch changes only temporary things:** stray hairs, spots, redness, a lip blemish.
   Never reshape, slim or move a feature, and never smooth skin texture away. Each change is its
   own layer.
7. **Refuse instead of guessing.** No face found, a weak alignment (ECC below the threshold), no
   neutral background, or a crop that leaves the frame are all refusals with a message. Never
   fall back to a made-up value.
8. **Check the picture, not just the exit code.** After any change to an image step, look at
   `preview.png`, `debug-spots.png` and a 100% crop of the face before calling it done.

## Commands

```sh
sh scripts/vision/build.sh                                  # Swift Vision helpers -> scripts/vision/bin/
python3 scripts/prep_source.py PHOTO --work W               # step 1
python3 scripts/ai_edit.py --preset outfit --ref W/source-crop.png --out W/ai-base.png [--confirm]
python3 scripts/composite.py --work W                       # step 3
python3 scripts/retouch.py --work W [...]                   # step 4
python3 scripts/build_psd.py --work W --out OUT             # step 5 (Photoshop)
python3 scripts/crops.py --work W --out OUT                 # step 6
python3 scripts/check_privacy.py                            # privacy gate
python3 -m unittest discover -s tests                       # offline tests
```

## Code conventions

- Python 3.10+, OpenCV + NumPy + Pillow only. Shared helpers go in `scripts/idphoto_common.py`.
- One script per playbook step, argparse, the module docstring as `--help`.
- Layers are named `NN-name.png`; the number is the stack order. Each script writes its layers
  and updates `layers/layers.json` with `update_manifest()`.
- Comments explain the technique. Never put personal details or incident stories in code.
- Swift helpers compile with `-target arm64-apple-macosx15.0`.

## Changing an image step

Run the full playbook on a test photo in a folder outside the repo. Compare `preview.png`
before and after your change, and check that `build_psd.py` still reports a flat-vs-preview
difference at or below 1.
