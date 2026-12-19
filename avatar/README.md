# Kleber avatar — test option 1: robot knight

Pixel art drawn as a 32x32 matrix of palette values in
`kleber_avatar.py` (`MATRIX` + `PALETTE`), rendered to PNG by replacing
each value with its color. No image model, no dependencies (stdlib only).

- `kleber-32.png` — the real 32x32 avatar, transparent background
- `kleber-preview.png` — same matrix at 512px (nearest-neighbor) for review

Regenerate after editing the matrix:

```powershell
python avatar/kleber_avatar.py --preview
```

This is a first test option; more variants can be added as sibling
matrices once the direction is picked.
