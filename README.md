# id-photo-studio

A playbook and scripts for turning an ordinary photo into passport and ID photos: white
background, plain collared shirt, light retouch, a layered Photoshop file and print-ready crops
for every common ID size.

It is a **hybrid** of three kinds of tool, each used only for what it is good at:

| Job | Tool | Why |
|---|---|---|
| Subject mask, face landmarks | Apple Vision (two small Swift CLIs) | Local, exact, free |
| New clothes and background; one local fix (e.g. a lip blemish) | AI image edit through Codex CLI `$imagegen` | Only a generative model can draw a shirt |
| The face itself, colour, retouch, sharpening | OpenCV / NumPy | Deterministic. The face stays the camera's own pixels |
| Layers and the final render | Adobe Photoshop (ExtendScript via `osascript`) | A real PSD you can open and adjust |

The key rule: **the AI never supplies the face.** An AI edit redraws the whole frame (about
1.6 MP, face included), so `composite.py` aligns the AI frame to your photo and puts your
original face and hair back over it. Only the shirt and background come from the AI.

## Requirements

- macOS 15+ on Apple silicon, Xcode command line tools (`swiftc`)
- Python 3.10+ with `pip install -r requirements.txt`
- [Codex CLI](https://github.com/openai/codex) signed in with ChatGPT (for the AI steps)
- Adobe Photoshop (for the PSD; everything else works without it)

```sh
sh scripts/vision/build.sh            # builds scripts/vision/bin/{fgmask,landmarks}
git config core.hooksPath .githooks   # privacy gate + tests on every commit
```

## The playbook

Every step reads and writes one **work folder outside this repo**. The scripts refuse a
folder inside it, so no photo can be committed by accident.

```sh
W=~/Pictures/id-photo-work            # anything outside the repo
OUT=~/Pictures/id-photo-final
```

### 0. Shoot (or pick) the source photo

- Face the camera square-on with the head level and both ears visible.
- Leave space above the hair and at the sides, and keep the shoulders in frame.
- Light it evenly with no hard shadow on one side of the face. A plain light wall is best.
- No glasses, and hair off the eyebrows if the authority asks for it.
- Prefer the highest-resolution file. A phone JPEG works, and so does a RAW converted to TIFF or PNG.

### 1. Prepare: upright square crop + subject mask

```sh
python3 scripts/prep_source.py PHOTO.jpg --work $W           # auto crop from Vision
python3 scripts/prep_source.py PHOTO.jpg --work $W --box x0,y0,x1,y1   # or by hand
```

The EXIF rotation is baked into the pixels, because AI tools have been seen to ignore it. Check
`$W/source-crop.png`: the whole head of hair must be inside the frame.

### 2. AI: outfit and background (one turn, dry run first)

```sh
python3 scripts/ai_edit.py --preset outfit --ref $W/source-crop.png --out $W/ai-base.png
python3 scripts/ai_edit.py --preset outfit --ref $W/source-crop.png --out $W/ai-base.png --confirm
```

The dry run prints the prompt and **whose ChatGPT plan pays** for the turn. The result is
tri-state, read off the file bytes: `0 ok`, `1 refused` (nothing spent) or `2 unknown`. An
`unknown` result means check `$CODEX_HOME/generated_images` by hand; do not simply re-run.

### 3. Composite: your face back over the AI frame

```sh
python3 scripts/composite.py --work $W
```

This aligns the AI frame with ECC and refuses below 0.90. It sets the white balance from the neutral
background, removes the wall colour from hair edges, and keeps your skin and hair where the AI
drew skin and hair. Open `$W/composite.png`.

### 4. Retouch (each fix is its own layer)

```sh
python3 scripts/retouch.py --work $W                       # defaults: blemishes, tone, lips, eyes, sharpen
python3 scripts/retouch.py --work $W --heal-box 900,1400,1000,1600 --heal-spot 980,1390,20
```

| Layer | What it does | Control |
|---|---|---|
| 04 heal boxes | Removes thin dark lines (a stray hair, lint) inside the boxes you give | `--heal-box` |
| 05 blemishes | Heals small round spots inside the face. Never touches the nose or ear outlines; stubble stays | `--heal-spot`, `--no-blemish` |
| 06 skin tone | Frequency separation on **colour only**; shading untouched | `--tone 0.6` |
| 07 lip colour | Evens out the lip colour | `--lip 0.85` |
| 08 AI patch | One AI-fixed region, blended back through a mask | see 4b |
| 09 eye whites | Reduces redness; irises untouched | `--eyes 0.5` |
| 10 sharpen | High-pass in Overlay blend, subject only | `--sharpen 2.0` |

Coordinates are in `source-crop.png` pixels. Check `$W/preview.png`, and `$W/debug-spots.png`,
where green shows every healed pixel. If anything green sits on a feature, lower the setting or
heal by hand.

#### 4b. A local AI fix (optional)

For something inpainting cannot fix well, such as a cold sore on the lip:

```sh
python3 scripts/region_crop.py --work $W --region mouth
python3 scripts/ai_edit.py --preset lip-heal --ref $W/region-mouth.png --out $W/ai-mouth.png --confirm
python3 scripts/retouch.py --work $W --ai-patch ai-mouth.png --ai-region region-mouth.json
```

Only the region crop is sent to the AI. The result is aligned back (refused below 0.95), and only
the lower lip is blended through a feathered mask.

### 5. Build the layered PSD

```sh
python3 scripts/build_psd.py --work $W --out $OUT
```

This writes `id-photo-master-layered.psd`, one layer per step, with sharpening as an Overlay layer.
Photoshop's flat render must match the numpy preview within 1 level, or the step fails.

### 6. Crops for every ID size

```sh
python3 scripts/crops.py --work $W --out $OUT                 # all presets
python3 scripts/crops.py --work $W --out $OUT --preset 4x6cm --preset 35x45mm
```

Presets are in [`data/id-presets.json`](data/id-presets.json): 4×6 cm, 3×4 cm, 35×45 mm,
2×2 in and 33×48 mm at 600 ppi. Each one places the head at its share of the photo height,
measured from crown to chin, and centres on the head outline. Head shares are starting points:
**check the issuing authority's current rules** before printing.

## Retouch policy

An ID photo has to look like you. These scripts therefore:

- never reshape, slim or move a feature, and never smooth skin texture away;
- change only temporary things: stray hairs, spots, redness, a lip blemish;
- keep the AI away from the face, except one small region you choose, through a mask;
- keep every change on its own layer so it can be switched off.

The shirt and background are AI-made. Whether an authority accepts an edited photo is its
decision. Some ask for unedited photos, so check before you submit.

## Privacy

This repository is public and holds **code only**. `scripts/check_privacy.py` runs as the
pre-commit hook and in CI. It fails on:

- any image, RAW, PSD or HEIC file, detected by extension **or** by file bytes;
- email addresses, phone numbers and runs of 9+ digits;
- absolute home paths that name a real user;
- any entry in a local, gitignored `.privacy-denylist`: put your own names, emails and handles
  there.

It never prints a matched value. Work and output folders must be outside the repo, and every
script refuses one inside it.

## Tests

```sh
python3 -m unittest discover -s tests
```

## Layout

```
scripts/
  prep_source.py   ai_edit.py   composite.py   region_crop.py
  retouch.py       build_psd.py crops.py       check_privacy.py
  idphoto_common.py
  vision/          fgmask.swift landmarks.swift build.sh
data/id-presets.json
tests/
.githooks/pre-commit
.github/workflows/privacy.yml
CLAUDE.md  AGENTS.md   (identical: guidance for coding agents)
```
