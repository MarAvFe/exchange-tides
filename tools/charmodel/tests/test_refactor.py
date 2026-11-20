"""Wren rebuilt from characters/wren.json + variants.json must match the
geometry and colours of the pre-refactor one-file model (fingerprint taken
from tests/wren_legacy.py.txt before the split)."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))
import kit

fp = json.loads((Path(__file__).parent / "wren_fingerprint.json").read_text())
bad = 0
for v, want in fp.items():
    parts, _, _ = kit.build(kit.load(f"wren:{v}"))
    got = {n: [round(s.volume, 2)] + [round(x, 2) for x in (*s.bounding_box().min, *s.bounding_box().max)] for n, s, c in parts}
    cols = {n: [round(x, 3) for x in c] for n, s, c in parts}
    wcols = {n: [round(x, 3) for x in c] for n, c in want.pop("_colors").items()}
    diffs = [n for n in set(got) | set(want) if n not in got or n not in want
             or any(abs(a - b) > 0.02 for a, b in zip(got[n], want[n]))]
    print(f"{v}: {'same geometry' if not diffs else 'DIFF ' + ', '.join(sorted(diffs))}"
          f"; colour changes: {sorted(n for n in wcols if any(abs(a - b) > 0.01 for a, b in zip(wcols[n], cols[n]))) or 'none'}")
    bad += bool(diffs) + any(any(abs(a - b) > 0.01 for a, b in zip(wcols[n], cols[n])) for n in wcols)
sys.exit(1 if bad else 0)
