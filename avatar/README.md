# Kleber avatar — test 2: Tibia-style golem knight

Pixel art drawn as a 32x32 matrix of palette values in
`kleber_avatar.py` (`MATRIX` + `PALETTE`), rendered to PNG by replacing
each value with its color. No image model, no dependencies (stdlib only).

Tibia sprite conventions applied: 32x32 tile, 1-bit transparency,
pure-black outline at the background, light from the top-left
(no pillow shading), muted earthy palette, asymmetric oblique pose.
Kleber is a mago-mechanical golem knight: riveted steel helm with an
amber antenna orb, plate armor with red tabard, wooden shield, sword.

- `kleber-32.png` — the real 32x32 avatar, transparent background
- `kleber-preview.png` — same matrix at 512px (nearest-neighbor) for review

Regenerate after editing the matrix:

```powershell
python avatar/kleber_avatar.py --preview
```

Test option only; more variants can be added as sibling matrices once
the direction is picked.
