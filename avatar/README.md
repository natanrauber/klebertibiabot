# Kleber avatar — test 4: Last Planegazer perspective

Pixel art drawn as a 32x32 matrix of palette values in
`kleber_avatar.py` (`MATRIX` + `PALETTE`), rendered to PNG by replacing
each value with its color. No image model, no dependencies (stdlib only).

Redrawn in the reference sprite's perspective and proportions: diagonal
NW->SE composition, oversized head upper-left, huge gold pauldrons
flanking the head (right one lower), foreshortened dark robe, pale
tattered skirt, right arm trailing down-right holding the black cube,
one boot planted bottom-center, the other trailing right. Original
matrix, not a copy of the game sprite.

- `kleber-32.png` — the real 32x32 avatar, transparent background
- `kleber-preview.png` — same matrix at 512px (nearest-neighbor) for review

Regenerate after editing the matrix:

```powershell
python avatar/kleber_avatar.py --preview
```
