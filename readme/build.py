#!/usr/bin/env python3
"""Rebuild the profile images in assets/ and the generated parts of README.md.

Usage: python3 readme/build.py [--data DIR] [--save DIR] [--static]
  --data DIR  read DIR/data.json instead of fetching (offline preview)
  --save DIR  write the fetched data to DIR/data.json
  --static    omit animation (for previews that capture the first frame)

Only public data is used. In Actions, GITHUB_TOKEN raises the API rate limit.
Text is drawn from the JetBrains Mono outlines in readme/glyphs.json (OFL).
Everything is generated and checked in memory first; a failure changes nothing.
"""
import argparse
import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HERE = os.path.join(ROOT, "readme")
ASSETS = os.path.join(ROOT, "assets")
README = os.path.join(ROOT, "README.md")
USER = "hex1n"
W, HALF, INSET = 840, 420, 6
MAX_BYTES = 80_000
GENERATED = re.compile(r"^(hero|activity|projects|skills|tile-.+)-(dark|light)\.svg$")

THEMES = {
    "dark": dict(card="#14171d", line="#262b34", fg="#e8eaef", sub="#a7adb9", muted="#737a87",
                 chip="#1c2028", accent="#f2a43a",
                 heat=["#1d2129", "#4b3714", "#81581a", "#bf8021", "#f2a43a"]),
    "light": dict(card="#fbfaf6", line="#e4e0d6", fg="#1b1f25", sub="#4a505b", muted="#7a808b",
                  chip="#f1eee6", accent="#b35f0a",
                  heat=["#ece8de", "#f5d7a4", "#eeb35c", "#d6871f", "#b35f0a"]),
}
LANG_COLORS = {"Java": "#b07219", "Go": "#00ADD8", "JavaScript": "#f1e05a", "TypeScript": "#3178c6",
               "Python": "#3572A5", "Shell": "#89e051", "HTML": "#e34c26", "CSS": "#663399",
               "Vue": "#41b883", "Markdown": "#4a83c4"}

GLYPHS = json.load(open(os.path.join(HERE, "glyphs.json"), encoding="utf-8"))
CONTENT = json.load(open(os.path.join(HERE, "content.json"), encoding="utf-8"))
ADVANCE = 600  # JetBrains Mono is monospaced: every glyph advances 600 of 1000 units


class Stop(Exception):
    pass


# ---------- data ----------

def get(url):
    headers = {"User-Agent": f"{USER}-profile-readme", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=30) as res:
            return res.read().decode("utf-8")
    except (urllib.error.URLError, TimeoutError) as exc:
        raise Stop(f"could not fetch {url}: {exc}") from exc


def contributions():
    page = get(f"https://github.com/users/{USER}/contributions")
    total = re.search(r"([\d,]+)\s+contributions?\s+in the last year", page)
    counts = {}
    for target, text in re.findall(r'<tool-tip[^>]*\bfor="([^"]+)"[^>]*>([^<]*)</tool-tip>', page):
        number = re.match(r"\s*([\d,]+) contributions? on", text)
        counts[target] = int(number.group(1).replace(",", "")) if number else 0
    days = []
    for tag in re.findall(r"<td\b[^>]*\bdata-date=[^>]*>", page):
        attr = dict(re.findall(r'([\w-]+)="([^"]*)"', tag))
        days.append([attr["data-date"], int(attr.get("data-level", 0)), counts.get(attr.get("id"), 0)])
    if not total or len(days) < 300:
        raise Stop("could not read the contribution calendar (page layout may have changed)")
    return {"total": int(total.group(1).replace(",", "")), "days": sorted(days)}


def fetch():
    user = json.loads(get(f"https://api.github.com/users/{USER}"))
    repos = json.loads(get(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner"))
    repos = [dict(name=r["name"], language=r["language"], pushed_at=r["pushed_at"], stars=r["stargazers_count"],
                  fork=r["fork"], archived=r["archived"], description=r["description"]) for r in repos]
    cutoff = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    active = [r for r in repos if not r["fork"] and not r["archived"] and r["pushed_at"] >= cutoff]
    languages = {}
    for repo in active:
        for lang, size in json.loads(get(f"https://api.github.com/repos/{USER}/{repo['name']}/languages")).items():
            languages[lang] = languages.get(lang, 0) + size
    return {"created_at": user["created_at"], "repos": repos, "active": [r["name"] for r in active],
            "languages": languages, "contributions": contributions()}


# ---------- drawing ----------

def width(text, size):
    return len(text) * ADVANCE * size / 1000


def fit(text, size, maxw):
    limit = int(maxw // (ADVANCE * size / 1000))
    return text if len(text) <= limit else text[: max(limit - 1, 1)].rstrip() + "…"


def wrap(text, size, maxw, lines):
    limit = int(maxw // (ADVANCE * size / 1000))
    out, line = [], ""
    for word in text.split():
        if line and len(line) + 1 + len(word) > limit:
            out.append(line)
            line = word
        else:
            line = f"{line} {word}".strip()
    out.append(line)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = fit(out[-1] + " …", size, maxw) if len(out[-1]) + 2 > limit else out[-1] + " …"
    return out


class Svg:
    def __init__(self, w, h, theme, label, motion):
        self.w, self.h, self.t, self.label, self.motion = w, h, THEMES[theme], label, motion
        self.body, self.defs = [], {}

    def add(self, markup):
        self.body.append(markup)

    def anim(self, cls, delay):
        return f' class="{cls}" style="animation-delay:{delay:.2f}s"' if self.motion else ""

    def text(self, text, x, y, size, fill, bold=False, anchor="start", typing=None):
        face = "bold" if bold else "regular"
        k = size / 1000
        if anchor == "end":
            x -= width(text, size)
        elif anchor == "middle":
            x -= width(text, size) / 2
        uses = []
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

    def card(self, x=INSET, y=INSET, w=None, h=None):
        w = (self.w - 2 * INSET) if w is None else w
        h = (self.h - 2 * INSET) if h is None else h
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{self.t["card"]}" stroke="{self.t["line"]}"/>')

    def chip(self, text, x, y, size=20):
        w = width(text, size) + 24
        self.add(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="34" rx="8" fill="{self.t["chip"]}" stroke="{self.t["line"]}"/>')
        self.text(text, x + 12, y + 24, size, self.t["sub"])
        return w

    def render(self):
        css = ""
        if self.motion:
            css = ("@media (prefers-reduced-motion:no-preference){"
                   "@keyframes tc{from{opacity:0}}.tc{animation:tc .01s linear both}"
                   "@keyframes blink{50%{opacity:0}}.cur{animation:blink 1.1s steps(1) infinite}"
                   "@keyframes fade{from{opacity:0;transform:translateY(8px)}}.fade{animation:fade .7s ease-out both}"
                   "@keyframes pop{from{opacity:0}}.pop{animation:pop .5s ease-out both}"
                   "@keyframes grow{from{transform:scaleX(0)}}"
                   ".grow{transform-box:fill-box;transform-origin:left;animation:grow .9s cubic-bezier(.2,.7,.2,1) both}}")
        defs = "".join(f'<path id="{gid}" d="{d}"/>' for gid, d in sorted(self.defs.items()) if d)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-label="{html.escape(self.label)}">' + (f"<style>{css}</style>" if css else "")
                + f"<defs>{defs}</defs>" + "".join(self.body) + "</svg>\n")


def section_head(s, title, meta=None):
    s.text(title, 44, 58, 30, s.t["fg"], bold=True)
    s.add(f'<rect x="44" y="70" width="36" height="3" rx="1.5" fill="{s.t["accent"]}"/>')
    if meta:
        s.text(fit(meta, 20, s.w - 88 - width(title, 30) - 24), s.w - 44, 56, 20, s.t["muted"], anchor="end")


# ---------- sections ----------

def hero(theme, data, motion):
    c = CONTENT["hero"]
    label = f'{c["name"]} - {c["title"]} - {c["tagline"]}'
    s = Svg(W, 330, theme, label, motion)
    t = s.t
    s.card()
    s.text("~/" + c["name"], 44, 66, 24, t["accent"])
    prompt_x = 44 + width("~/" + c["name"] + " ", 24)
    s.text("$", prompt_x, 66, 24, t["muted"])
    cmd_x = prompt_x + width("$ ", 24)
    s.text("whoami", cmd_x, 66, 24, t["fg"], typing=0.4)
    cursor_x = cmd_x + width("whoami", 24) + 6
    s.add(f'<rect x="{cursor_x:.1f}" y="46" width="13" height="24" fill="{t["accent"]}"{s.anim("cur", 0.9)}/>')
    since = data["created_at"][:4]
    s.text(f"on GitHub since {since}", W - 44, 66, 20, t["muted"], anchor="end")
    s.add(f'<g{s.anim("fade", 0.9)}>')
    s.text(c["name"], 44, 160, 76, t["fg"], bold=True)
    s.text(c["title"], 44, 212, 28, t["fg"])
    s.text(fit(c["tagline"], 24, W - 88), 44, 250, 24, t["sub"])
    s.add("</g>")
    x = 44
    for i, tag in enumerate(c["tags"]):
        if x + width(tag, 20) + 24 > W - 44:
            break
        s.add(f'<g{s.anim("pop", 1.3 + i * 0.08)}>')
        x += s.chip(tag, x, 272) + 10
        s.add("</g>")
    heat = t["heat"]
    pattern = [[1, 2, 0, 3], [2, 4, 3, 1], [0, 3, 4, 2], [3, 1, 2, 4]]
    for r, row in enumerate(pattern):
        for col, level in enumerate(row):
            px, py = W - 44 - 4 * 24 + col * 24 + 3, 108 + r * 24
            s.add(f'<rect x="{px}" y="{py}" width="18" height="18" rx="4" fill="{heat[level]}"{s.anim("pop", 0.6 + (r + col) * 0.07)}/>')
    return s.render()


def activity(theme, data, motion):
    contrib = data["contributions"]
    langs = sorted(data["languages"].items(), key=lambda kv: -kv[1])
    total_bytes = sum(v for _, v in langs) or 1
    top = [(name, size / total_bytes) for name, size in langs[:5]]
    rest = 1 - sum(share for _, share in top)
    if rest > 0.005:
        top.append(("Other", rest))
    label = (f'Activity - {contrib["total"]:,} contributions in the last year; {len(data["repos"])} public repositories, '
             f'{len(data["active"])} active in the last year; languages: '
             + ", ".join(f"{n} {p * 100:.1f}%" for n, p in top))
    rows = (len(top) + 2) // 3
    s = Svg(W, 422 + rows * 34, theme, label, motion)
    t = s.t
    s.card()
    section_head(s, "Activity", f'{contrib["total"]:,} contributions in the last year')

    first = dt.date.fromisoformat(contrib["days"][0][0])
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)  # back to Sunday
    step, cell = 14, 11
    cols = (dt.date.fromisoformat(contrib["days"][-1][0]) - start).days // 7 + 1
    x0 = (W - (cols * step - (step - cell))) / 2
    for day, level, _count in contrib["days"]:
        d = dt.date.fromisoformat(day)
        col, row = (d - start).days // 7, (d.weekday() + 1) % 7
        s.add(f'<rect x="{x0 + col * step:.1f}" y="{96 + row * step}" width="{cell}" height="{cell}" rx="2.5" '
              f'fill="{t["heat"][min(level, 4)]}"{s.anim("pop", 0.2 + col * 0.012)}/>')
    lx = W - 44 - 5 * 15 - 6 - width("More", 18)
    s.text("Less", lx - 12, 224, 18, t["muted"], anchor="end")
    for i, color in enumerate(t["heat"]):
        s.add(f'<rect x="{lx + i * 15:.1f}" y="211" width="11" height="11" rx="2.5" fill="{color}"/>')
    s.text("More", lx + 5 * 15 + 6, 224, 18, t["muted"])

    stats = [(f'{contrib["total"]:,}', "contributions"), (str(len(data["repos"])), "public repos"),
             (str(len(data["active"])), "active this year")]
    for i, (value, name) in enumerate(stats):
        x = 44 + i * 256
        s.add(f'<g{s.anim("fade", 0.6 + i * 0.12)}>')
        s.text(value, x, 284, 38, t["fg"], bold=True)
        s.text(name, x, 314, 20, t["muted"])
        s.add("</g>")

    s.text("Languages", 44, 364, 24, t["fg"], bold=True)
    s.text("by size, repos active this year", W - 44, 364, 18, t["muted"], anchor="end")
    bar_w, x = W - 88, 44.0
    s.add('<clipPath id="bar"><rect x="44" y="380" width="%d" height="12" rx="6"/></clipPath><g clip-path="url(#bar)">' % bar_w)
    for i, (name, share) in enumerate(top):
        seg = bar_w * share
        color = LANG_COLORS.get(name, t["muted"])
        s.add(f'<rect x="{x:.1f}" y="380" width="{seg + 0.5:.1f}" height="12" fill="{color}"{s.anim("grow", 0.8 + i * 0.1)}/>')
        x += seg
    s.add("</g>")
    for i, (name, share) in enumerate(top):
        x, y = 44 + (i % 3) * 256, 428 + (i // 3) * 34
        s.add(f'<circle cx="{x + 6}" cy="{y - 7}" r="6" fill="{LANG_COLORS.get(name, t["muted"])}"/>')
        s.text(name, x + 20, y, 20, t["sub"])
        s.text(f"{share * 100:.1f}%", x + 20 + width(name + " ", 20), y, 20, t["muted"])
    return s.render()


def projects_head(theme, motion):
    s = Svg(W, 96, theme, "Projects", motion)
    s.card()
    section_head(s, "Projects", "selected work")
    return s.render()


def tile(theme, project, repo, wide, motion):
    w = W if wide else HALF
    h = 250 if wide else 272
    desc = project.get("description") or (repo or {}).get("description") or ""
    lang = project.get("lang") or (repo or {}).get("language") or ""
    pushed = (repo or {}).get("pushed_at", "")
    updated = dt.date.fromisoformat(pushed[:10]).strftime("updated %b %Y") if pushed else ""
    label = f'{project["name"]} - {project["category"]}: {desc}' + (f" ({lang})" if lang else "")
    s = Svg(w, h, theme, label, motion)
    t = s.t
    s.card()
    s.add(f'<rect x="30" y="34" width="10" height="10" rx="2" fill="{t["accent"]}"/>')
    s.text(fit(project["category"].upper(), 18, w - 100), 50, 45, 18, t["muted"])
    s.text(fit(project["name"], 32, w - 60), 30, 96, 32, t["fg"], bold=True)
    for i, line in enumerate(wrap(desc, 20, w - 60, 2 if wide else 3)):
        s.text(line, 30, 136 + i * 28, 20, t["sub"])
    foot = h - 34
    if lang:
        s.add(f'<circle cx="36" cy="{foot - 7}" r="6" fill="{LANG_COLORS.get(lang, t["muted"])}"/>')
        s.text(lang, 50, foot, 20, t["sub"])
    stars = (repo or {}).get("stars", 0)
    right = " · ".join(x for x in (f"{stars} stars" if stars else "", updated) if x)
    if right:
        s.text(right, w - 30, foot, 18, t["muted"], anchor="end")
    return s.render()


def skills(theme, motion):
    groups = CONTENT["skills"]
    label = "Stack - " + "; ".join(f'{g["group"]}: {", ".join(g["items"])}' for g in groups)
    layout, y = [], 106
    for g in groups:
        x, row_y, chips = 300.0, y, []
        for item in g["items"]:
            cw = width(item, 20) + 24
            if x + cw > W - 44:
                x, row_y = 300.0, row_y + 44
            chips.append((item, x, row_y))
            x += cw + 10
        layout.append((g["group"], y, chips))
        y = row_y + 54
    s = Svg(W, y + 20, theme, label, motion)
    t = s.t
    s.card()
    section_head(s, "Stack")
    for i, (group, gy, chips) in enumerate(layout):
        s.text(fit(group, 20, 240), 44, gy + 24, 20, t["muted"])
        s.add(f'<g{s.anim("fade", 0.2 + i * 0.12)}>')
        for item, x, cy in chips:
            s.chip(item, x, cy)
        s.add("</g>")
    return s.render()


# ---------- README ----------

def picture(name, alt, width_pct="100%"):
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">'
            f'<img src="assets/{name}-light.svg" width="{width_pct}" alt="{html.escape(alt)}"></picture>')


def alt_of(svg):
    return html.unescape(re.search(r'aria-label="([^"]*)"', svg).group(1))


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def build(data, motion):
    files, blocks = {}, {}
    for theme in THEMES:
        files[f"hero-{theme}.svg"] = hero(theme, data, motion)
        files[f"activity-{theme}.svg"] = activity(theme, data, motion)
        files[f"projects-{theme}.svg"] = projects_head(theme, motion)
        files[f"skills-{theme}.svg"] = skills(theme, motion)
    repos = {r["name"]: r for r in data["repos"]}
    profile = f"https://github.com/{USER}"
    blocks["hero"] = picture("hero", alt_of(files["hero-light.svg"]))
    blocks["activity"] = picture("activity", alt_of(files["activity-light.svg"]))
    blocks["skills"] = picture("skills", alt_of(files["skills-light.svg"]))

    rows, pending = [], []
    items = CONTENT["projects"]
    for i, project in enumerate(items):
        name = project["name"]
        if name not in repos:
            raise Stop(f"project {name} is not a public repository of {USER}")
        remaining_half = sum(1 for p in items[i:] if not p.get("wide"))
        wide = bool(project.get("wide")) or (not pending and remaining_half == 1 and not project.get("wide") and
                                             all(p.get("wide") for p in items[i + 1:]))
        key = f"tile-{slug(name)}"
        for theme in THEMES:
            files[f"{key}-{theme}.svg"] = tile(theme, project, repos[name], wide, motion)
        link = f'<a href="{profile}/{name}">{picture(key, alt_of(files[f"{key}-light.svg"]), "100%" if wide else "50%")}</a>'
        if wide:
            if pending:
                rows.append("".join(pending))
                pending = []
            rows.append(link)
        else:
            pending.append(link)
            if len(pending) == 2:
                rows.append("".join(pending))
                pending = []
    if pending:
        rows.append("".join(pending))
    blocks["projects"] = picture("projects", "Projects") + "\n" + "\n".join(rows)
    return files, blocks


def check(files, readme, blocks):
    for name, text in files.items():
        if len(text.encode("utf-8")) > MAX_BYTES:
            raise Stop(f"{name} exceeds {MAX_BYTES:,} bytes")
        try:
            ET.fromstring(text)
        except ET.ParseError as exc:
            raise Stop(f"{name} is not valid XML: {exc}") from exc
    for name, block in blocks.items():
        pattern = re.compile(f"(<!-- {name}:start -->\n)(?:.*?\n)?(<!-- {name}:end -->)", re.S)
        if len(pattern.findall(readme)) != 1:
            raise Stop(f"README.md needs exactly one <!-- {name}:start --> / <!-- {name}:end --> pair")
        readme = pattern.sub(lambda m: m.group(1) + block + "\n" + m.group(2), readme)
    return readme


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data")
    ap.add_argument("--save")
    ap.add_argument("--static", action="store_true")
    args = ap.parse_args()
    try:
        if args.data:
            data = json.load(open(os.path.join(args.data, "data.json"), encoding="utf-8"))
        else:
            data = fetch()
        if args.save:
            os.makedirs(args.save, exist_ok=True)
            with open(os.path.join(args.save, "data.json"), "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=1)
        files, blocks = build(data, motion=not args.static)
        readme = check(files, open(README, encoding="utf-8").read(), blocks)
    except Stop as exc:
        sys.exit(f"build stopped, nothing changed: {exc}")
    os.makedirs(ASSETS, exist_ok=True)
    for name in os.listdir(ASSETS):
        if GENERATED.match(name) and name not in files:
            os.remove(os.path.join(ASSETS, name))
    for name, text in files.items():
        with open(os.path.join(ASSETS, name), "w", encoding="utf-8") as handle:
            handle.write(text)
    with open(README, "w", encoding="utf-8") as handle:
        handle.write(readme)
    print(f"built {len(files)} images; largest {max(len(t.encode()) for t in files.values()):,} bytes")


if __name__ == "__main__":
    main()
