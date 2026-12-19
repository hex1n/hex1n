#!/usr/bin/env python3
"""Rebuild assets/hero-dark.svg and assets/hero-light.svg from readme/content.json.

Usage: python3 readme/hero.py [--static]
  --static  omit animation (for previews that capture the first frame)

Run it after editing the hero in content.json, then commit the images.
Text is drawn from the JetBrains Mono outlines in readme/glyphs.json (OFL), so it
looks the same everywhere. Sizes assume phones show the image at about 0.41x:
keep text at 26 or more.
"""
import argparse
import html
import json
import os
import sys
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "readme")
ASSETS = os.path.join(ROOT, "assets")
W, PAD, ADVANCE = 840, 44, 600  # JetBrains Mono advances 600 of 1000 units per glyph

THEMES = {
    "dark": dict(card="#14171d", line="#262b34", fg="#e8eaef", sub="#a7adb9", muted="#737a87",
                 chip="#1c2028", accent="#f2a43a"),
    "light": dict(card="#fbfaf6", line="#e4e0d6", fg="#1b1f25", sub="#4a505b", muted="#7a808b",
                  chip="#f1eee6", accent="#b35f0a"),
}
GLYPHS = json.load(open(os.path.join(HERE, "glyphs.json"), encoding="utf-8"))
HERO = json.load(open(os.path.join(HERE, "content.json"), encoding="utf-8"))["hero"]


class Stop(Exception):
    pass


def width(text, size):
    return len(text) * ADVANCE * size / 1000


class Svg:
    def __init__(self, h, theme, label, motion):
        self.h, self.t, self.label, self.motion = h, THEMES[theme], label, motion
        self.body, self.defs = [], {}

    def add(self, markup):
        self.body.append(markup)

    def anim(self, cls, delay):
        return f' class="{cls}" style="animation-delay:{delay:.2f}s"' if self.motion else ""

    def text(self, text, x, y, size, fill, bold=False, typing=None):
        if x + width(text, size) > W - PAD + 0.5:
            raise Stop(f"text does not fit: {text!r} at size {size}")
        face, k, uses = ("bold" if bold else "regular"), size / 1000, []
        for i, ch in enumerate(text):
            if ch == " ":
                continue
            glyph = GLYPHS[face].get(ch)
            if glyph is None:
                raise Stop(f"no glyph for {ch!r}; use characters in readme/glyphs.json")
            gid = f"{face[0]}{ord(ch):x}"
            self.defs[gid] = glyph[1]
            extra = self.anim("tc", typing + i * 0.06) if typing is not None else ""
            uses.append(f'<use href="#{gid}" x="{i * ADVANCE}"{extra}/>')
        self.add(f'<g fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({k:.4f} {-k:.4f})">{"".join(uses)}</g>')

    def render(self):
        css = ("@media (prefers-reduced-motion:no-preference){"
               "@keyframes tc{from{opacity:0}}.tc{animation:tc .01s linear both}"
               "@keyframes blink{50%{opacity:0}}.cur{animation:blink 1.1s steps(1) infinite}"
               "@keyframes fade{from{opacity:0;transform:translateY(8px)}}.fade{animation:fade .7s ease-out both}}"
               ) if self.motion else ""
        defs = "".join(f'<path id="{gid}" d="{d}"/>' for gid, d in sorted(self.defs.items()) if d)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{self.h}" viewBox="0 0 {W} {self.h}" '
                f'role="img" aria-label="{html.escape(self.label)}">' + (f"<style>{css}</style>" if css else "")
                + f"<defs>{defs}</defs>" + "".join(self.body) + "</svg>\n")


def hero(theme, motion):
    label = f'{HERO["name"]} - {HERO["title"]} - ' + ", ".join(HERO["tags"])
    s = Svg(316, theme, label, motion)
    t = s.t
    s.add(f'<rect x="6" y="6" width="{W - 12}" height="304" rx="14" fill="{t["card"]}" stroke="{t["line"]}"/>')
    prompt = f'~/{HERO["name"]} '
    s.text(prompt, PAD, 70, 28, t["accent"])
    s.text("$", PAD + width(prompt, 28), 70, 28, t["muted"])
    cmd_x = PAD + width(prompt + "$ ", 28)
    s.text("whoami", cmd_x, 70, 28, t["fg"], typing=0.4)
    s.add(f'<rect x="{cmd_x + width("whoami", 28) + 6:.1f}" y="47" width="15" height="28" '
          f'fill="{t["accent"]}"{s.anim("cur", 0.9)}/>')
    s.add(f'<g{s.anim("fade", 0.9)}>')
    s.text(HERO["name"], PAD, 172, 88, t["fg"], bold=True)
    s.text(HERO["title"], PAD, 226, 36, t["sub"])
    s.add("</g>")
    x, size = PAD, 26
    for tag in HERO["tags"]:
        w = width(tag, size) + 28
        s.add(f'<rect x="{x:.1f}" y="250" width="{w:.1f}" height="40" rx="9" fill="{t["chip"]}" stroke="{t["line"]}"/>')
        s.text(tag, x + 14, 279, size, t["sub"])
        x += w + 12
    return s.render()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--static", action="store_true")
    args = ap.parse_args()
    try:
        files = {f"hero-{theme}.svg": hero(theme, not args.static) for theme in THEMES}
        for name, text in files.items():
            ET.fromstring(text)
    except (Stop, ET.ParseError) as exc:
        sys.exit(f"hero stopped, nothing changed: {exc}")
    os.makedirs(ASSETS, exist_ok=True)
    for name, text in files.items():
        with open(os.path.join(ASSETS, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    print("built " + ", ".join(f"{n} ({len(t.encode()):,} bytes)" for n, t in files.items()))


if __name__ == "__main__":
    main()
