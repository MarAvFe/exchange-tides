# Character kit

Characters as parametric 3D models (build123d), painted by the local ComfyUI.

- `characters/<id>.json` — one character: body proportions, palette, props (hat, hair, beard, coat, legwear), accessories, paint prompt.
- `kit.py` — the body and the prop library. New look = new function registered in `PROPS` / `ACCESSORIES`.
- `variants.json` — style overrides usable on any character (`wren:2_chibi`, `bale:7_toy`, ...).

```bash
uv venv -p 3.12 .venv && uv pip install -p .venv/bin/python build123d cairosvg   # once
.venv/bin/python render.py                 # all characters: 6-angle sheets, SVG, STL, humanoid checks
.venv/bin/python tests/test_refactor.py    # Wren still matches the pre-kit model
.venv/bin/python paint.py prep             # renders + OpenPose skeletons into ComfyUI/input
# start ComfyUI on Windows (localhost), then from /mnt/c/AI/ComfyUI_windows_portable:
./python_embeded/python.exe -I '\\wsl.localhost\Ubuntu\home\mavila\exchange-tides\tools\charmodel\paint.py' run
.venv/bin/python paint.py sheets           # out/paint/sheet_<view>.png
```
