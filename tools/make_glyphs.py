#!/usr/bin/env python3
"""Export JetBrains Mono outlines to readme/glyphs.json (development only).

Requires fontTools. The build itself reads glyphs.json with the standard library.
Usage: python3 tools/make_glyphs.py REGULAR.ttf BOLD.ttf
"""
import json
import os
import sys

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

CHARS = [chr(c) for c in range(32, 127)] + list("·—–→…★•▍")
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "readme", "glyphs.json")


def export(path):
    font = TTFont(path)
    upm = font["head"].unitsPerEm
    scale = 1000 / upm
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
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    data = {"upm": 1000, "regular": export(sys.argv[1]), "bold": export(sys.argv[2])}
    missing = [c for c in CHARS if c not in data["regular"] or c not in data["bold"]]
    with open(OUT, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, separators=(",", ":"))
    print(f"wrote {OUT}: {len(data['regular'])} glyphs; missing: {''.join(missing) or 'none'}")


if __name__ == "__main__":
    main()
