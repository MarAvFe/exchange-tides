
## Character model procedure test (tools/charmodel, 2026-11-20)
- Character: Captain Tobias Wren — tricorne, navy coat and queue make a distinctive silhouette — change `wren.py`.
- "SVG based model" read as: a 3D build123d model whose output includes vector SVG line art (4 views via hidden-line projection), plus shaded PNG turnarounds — to build *from* SVG silhouettes instead, extrude front/side SVG profiles and intersect them (visual hull).
- No image model used: geometry is pure code from a proportion table; renders come from a numpy z-buffer — add a ComfyUI pass on top of the renders if wanted.
- 8 variants are parameter overrides (`VARIANTS` in wren.py); `render.py` checks floor contact, head count, symmetry, sidedness, facing and part connectivity.
- Kit split (body + props + JSON): proven by tests/test_refactor.py against a fingerprint of the one-file model; the only deliberate change since is a solid coat skirt (a hollow one let legs poke through) — after another deliberate change, rewrite only the changed parts in tests/wren_fingerprint.json and say why.
- Paint-over = img2img from the model render (denoise 0.62) + OpenPose ControlNet from the model's joints (strength 0.7), DreamShaperXL Lightning, seed 1234 — tune DENOISE / CN_STRENGTH in paint.py; higher denoise invents costume, lower keeps the toy look.
- ComfyUI is started bound to 127.0.0.1 and driven by its own Windows Python, not --listen on the LAN — switch by passing --listen 0.0.0.0 and using the Windows host IP from WSL.
- No depth/lineart ControlNet was downloaded; OpenPose was already installed — a depth ControlNet would hold silhouettes tighter if paint drift becomes a problem.
- Arm lengths use adult ratios (upper arm 0.215 B, forearm 0.17 B, hand ~0.12 B, B = floor-to-chin), so hanging fingertips reach mid-thigh (~0.38 H); render.py now checks this for bodies of 6+ heads — change `ua, fa` in kit.py for deliberately stylised arms.
