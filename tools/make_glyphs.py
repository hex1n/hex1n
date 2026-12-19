#!/usr/bin/env python3
"""Export font outlines to readme/glyphs.json (development only).

Requires fontTools. The build itself reads glyphs.json with the standard library.
Usage: python3 tools/make_glyphs.py FACE=FONT.ttf [FACE=FONT.ttf ...]
  e.g. sans=Inter-Regular.ttf sans-semi=Inter-SemiBold.ttf sans-bold=Inter-Bold.ttf
       mono=JetBrainsMono-Regular.ttf mono-medium=JetBrainsMono-Medium.ttf
Inter comes from its variable font: fonttools varLib.instancer Inter.ttf wght=400 opsz=24.
"""
import json
import os
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

CHARS = [chr(c) for c in range(32, 127)] + list("·—–→←↗…•’‘“”✓×")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "readme", "glyphs.json")


def export(path):
    font = TTFont(path)
    scale = 1000 / font["head"].unitsPerEm
    cmap, glyphs, hmtx = font.getBestCmap(), font.getGlyphSet(), font["hmtx"]
    table = {}
    for ch in CHARS:
        name = cmap.get(ord(ch))
        if name is None:
            continue
        pen = SVGPathPen(glyphs, lambda v: str(round(v)))
        glyphs[name].draw(TransformPen(pen, (scale, 0, 0, scale, 0, 0)))
        table[ch] = [round(hmtx[name][0] * scale), pen.getCommands()]
    return table


def main():
    pairs = [arg.split("=", 1) for arg in sys.argv[1:]]
    if not pairs or any(len(p) != 2 for p in pairs):
        sys.exit(__doc__)
    data = {"upm": 1000}
    for face, path in pairs:
        data[face] = export(path)
        missing = "".join(c for c in CHARS if c not in data[face])
        print(f"{face}: {len(data[face])} glyphs from {os.path.basename(path)}; missing: {missing or 'none'}")
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT} ({os.path.getsize(OUT):,} bytes)")


if __name__ == "__main__":
    main()
