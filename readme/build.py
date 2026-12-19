#!/usr/bin/env python3
"""Rebuild the profile images in assets/ and the generated parts of README.md.

Usage: python3 readme/build.py [--data DIR] [--save DIR] [--static]
  --data DIR  read DIR/data.json instead of fetching (offline preview)
  --save DIR  write the fetched data to DIR/data.json
  --static    omit animation (for previews that capture the first frame)

Only public data is shown. Languages come from GraphQL, which needs GITHUB_TOKEN.
Actions provides one. A personal token also sees private repositories: the build
drops them, but prefer --data for local previews.
Text is drawn from outlines in readme/glyphs.json (Inter and JetBrains Mono, OFL).
Phones show the images at about 0.41x, so text stays at 26 or more.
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
W, HALF, INSET, PAD = 840, 420, 6, 48
MAX_BYTES = 80_000
GENERATED = re.compile(r"^(hero|activity|projects|footer|tile-.+)-(dark|light)\.svg$")

THEMES = {
    "dark": dict(card="#13161c", line="#262b34", fg="#eceef2", sub="#b4b9c3", muted="#8b919c",
                 chip="#1b1f27", accent="#f2a43a",
                 heat=["#1d2129", "#4b3714", "#81581a", "#bf8021", "#f2a43a"]),
    "light": dict(card="#fbfaf6", line="#e4e0d6", fg="#191c21", sub="#454b55", muted="#6c727c",
                  chip="#f1eee6", accent="#b0590a",
                  heat=["#ece8de", "#f5d7a4", "#eeb35c", "#d6871f", "#b0590a"]),
}
LANG_COLORS = {"Java": "#b07219", "Go": "#00ADD8", "JavaScript": "#f1e05a", "TypeScript": "#3178c6",
               "Python": "#3572A5", "Shell": "#89e051", "HTML": "#e34c26", "CSS": "#663399",
               "Vue": "#41b883"}

GLYPHS = json.load(open(os.path.join(HERE, "glyphs.json"), encoding="utf-8"))
CONTENT = json.load(open(os.path.join(HERE, "content.json"), encoding="utf-8"))


class Stop(Exception):
    pass


# ---------- data ----------

def get(url, body=None):
    headers = {"User-Agent": f"{USER}-profile-readme", "Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=headers), timeout=30) as res:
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
    if not total or len(days) < 300 or sum(d[2] for d in days) == 0:
        raise Stop("could not read the contribution calendar (page layout may have changed)")
    return {"total": int(total.group(1).replace(",", "")), "days": sorted(days)}


def commit_languages():
    if not os.environ.get("GITHUB_TOKEN"):
        raise Stop("languages need GITHUB_TOKEN (use --data for local previews)")
    query = ("query($login:String!){user(login:$login){contributionsCollection{"
             "commitContributionsByRepository(maxRepositories:100){"
             "repository{nameWithOwner isPrivate isFork primaryLanguage{name}} contributions{totalCount}}}}}")
    res = json.loads(get("https://api.github.com/graphql", {"query": query, "variables": {"login": USER}}))
    if res.get("errors") or not res.get("data"):
        raise Stop(f"GraphQL failed: {res.get('errors')}")
    langs = {}
    for item in res["data"]["user"]["contributionsCollection"]["commitContributionsByRepository"]:
        repo = item["repository"]
        if repo["isPrivate"] or repo["isFork"] or not repo["primaryLanguage"]:
            continue
        name = repo["primaryLanguage"]["name"]
        langs[name] = langs.get(name, 0) + item["contributions"]["totalCount"]
    if not langs:
        raise Stop("no public commits with a language")
    return langs


def fetch():
    user = json.loads(get(f"https://api.github.com/users/{USER}"))
    repos = json.loads(get(f"https://api.github.com/users/{USER}/repos?per_page=100&type=owner"))
    repos = [dict(name=r["name"], language=r["language"], pushed_at=r["pushed_at"], stars=r["stargazers_count"],
                  description=r["description"]) for r in repos if not r["fork"]]
    return {"created_at": user["created_at"], "repos": repos,
            "commit_languages": commit_languages(), "contributions": contributions()}


def streaks(days):
    active = [d for d in days if d[2] > 0]
    longest = run = 0
    for _, _, count in days:
        run = run + 1 if count > 0 else 0
        longest = max(longest, run)
    return len(active), longest


# ---------- drawing ----------

def width(text, size, face="sans"):
    table = GLYPHS[face]
    return sum(table[ch][0] if ch in table else 600 for ch in text) * size / 1000


def fit(text, size, maxw, face="sans"):
    if width(text, size, face) <= maxw:
        return text
    while text and width(text + "…", size, face) > maxw:
        text = text[:-1]
    return text.rstrip() + "…"


def wrap(text, size, maxw, lines, face="sans"):
    out, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and width(trial, size, face) > maxw:
            out.append(line)
            line = word
        else:
            line = trial
    out.append(line)
    if len(out) > lines:
        out = out[:lines]
        out[-1] = fit(out[-1] + " …", size, maxw, face)
    return out


class Svg:
    def __init__(self, w, h, theme, label, motion):
        self.w, self.h, self.t, self.label, self.motion = w, h, THEMES[theme], label, motion
        self.body, self.defs, self.css = [], {}, []

    def add(self, markup):
        self.body.append(markup)

    def anim(self, cls, delay):
        return f' class="{cls}" style="animation-delay:{delay:.2f}s"' if self.motion else ""

    def text(self, text, x, y, size, fill, face="sans", anchor="start", cls="", traced=False):
        table, k = GLYPHS.get(face), size / 1000
        if table is None:
            raise Stop(f"unknown face {face}")
        w = width(text, size, face)
        x = x - w if anchor == "end" else x - w / 2 if anchor == "middle" else x
        if x < -0.5 or x + w > self.w + 0.5:
            raise Stop(f"text leaves the image: {text!r}")
        uses, pen = [], 0
        for ch in text:
            glyph = table.get(ch)
            if glyph is None:
                raise Stop(f"no glyph for {ch!r} in {face}; use characters in readme/glyphs.json")
            if glyph[1]:
                gid = f"{'t' if traced else ''}{face.replace('-', '')}{ord(ch):x}"
                self.defs[gid] = (glyph[1], traced)
                uses.append(f'<use href="#{gid}" x="{pen}"/>')
            pen += glyph[0]
        extra = f' class="{cls}"' if cls else ""
        self.add(f'<g{extra} fill="{fill}" transform="translate({x:.1f} {y:.1f}) scale({k:.4f} {-k:.4f})">{"".join(uses)}</g>')
        return w

    def card(self, x=INSET, y=INSET, w=None, h=None):
        w = (self.w - 2 * INSET) if w is None else w
        h = (self.h - 2 * INSET) if h is None else h
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="18" fill="{self.t["card"]}" stroke="{self.t["line"]}"/>')

    def chip(self, text, x, y, size=26):
        w = width(text, size, "mono") + 30
        self.add(f'<rect x="{x:.1f}" y="{y}" width="{w:.1f}" height="46" rx="10" fill="{self.t["chip"]}" stroke="{self.t["line"]}"/>')
        self.text(text, x + 15, y + 32, size, self.t["sub"], face="mono")
        return w

    def render(self):
        css = "".join(self.css)
        if self.motion:
            css += ("@media (prefers-reduced-motion:no-preference){"
                    "@keyframes fade{from{opacity:0;transform:translateY(10px)}}.fade{animation:fade .8s ease-out both}"
                    "@keyframes pop{from{opacity:0}}.pop{animation:pop .5s ease-out both}"
                    "@keyframes grow{from{transform:scaleX(0)}}"
                    ".grow{transform-box:fill-box;transform-origin:left;animation:grow 1s cubic-bezier(.2,.7,.2,1) both}"
                    "@keyframes trace{0%{stroke-dashoffset:1;fill-opacity:0;stroke-opacity:1}"
                    "65%{stroke-dashoffset:0;fill-opacity:0;stroke-opacity:1}100%{stroke-dashoffset:0;fill-opacity:1;stroke-opacity:0}}"
                    f".trace{{stroke:{self.t['accent']};stroke-width:14;stroke-dasharray:1 1;animation:trace 2.2s ease-in-out .2s both}}"
                    "@keyframes blink{50%{opacity:0}}.cur{animation:blink 1.1s steps(1) 2.4s infinite}}")
        length = ' pathLength="1"'
        defs = "".join(f'<path id="{gid}" d="{d}"{length if traced else ""}/>'
                       for gid, (d, traced) in sorted(self.defs.items()))
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" viewBox="0 0 {self.w} {self.h}" '
                f'role="img" aria-label="{html.escape(self.label)}">' + (f"<style>{css}</style>" if css else "")
                + f"<defs>{defs}</defs>" + "".join(self.body) + "</svg>\n")


def section_head(s, title, meta=None):
    s.text(title, PAD, 72, 40, s.t["fg"], face="sans-bold")
    s.add(f'<rect x="{PAD}" y="90" width="44" height="5" rx="2.5" fill="{s.t["accent"]}"/>')
    if meta:
        room = s.w - 2 * PAD - width(title, 40, "sans-bold") - 24
        s.text(fit(meta, 26, room, "mono"), s.w - PAD, 70, 26, s.t["muted"], face="mono", anchor="end")


# ---------- sections ----------

def hero(theme, data, motion):
    c = CONTENT["hero"]
    tagline = wrap(c["tagline"], 30, W - 2 * PAD, 2)
    label = f'{c["name"]} - {c["title"]} - {c["tagline"]} - ' + ", ".join(c["tags"])
    h = 452 + 40 * (len(tagline) - 1)
    s = Svg(W, h, theme, label, motion)
    t = s.t
    s.card()
    s.add(f'<rect x="{INSET}" y="{INSET + 24}" width="6" height="64" rx="3" fill="{t["accent"]}"/>')
    x = s.text("$ whoami", PAD, 72, 26, t["muted"], face="mono")
    s.add(f'<rect x="{PAD + x + 8:.1f}" y="50" width="14" height="28" fill="{t["accent"]}"{s.anim("cur", 0)}/>')
    s.text(f'since {data["created_at"][:4]}', W - PAD, 72, 26, t["muted"], face="mono", anchor="end")
    s.text(c["name"], PAD - 4, 214, 136, t["fg"], face="sans-bold", cls="trace" if motion else "", traced=motion)
    s.add(f'<g{s.anim("fade", 1.5)}>')
    s.text(c["title"], PAD, 278, 42, t["fg"], face="sans-semi")
    for i, line in enumerate(tagline):
        s.text(line, PAD, 326 + 40 * i, 30, t["sub"])
    s.add("</g>")
    x, y = PAD, h - 92
    for i, tag in enumerate(c["tags"]):
        if x + width(tag, 26, "mono") + 30 > W - PAD:
            break
        s.add(f'<g{s.anim("pop", 1.9 + i * 0.08)}>')
        x += s.chip(tag, x, y) + 12
        s.add("</g>")
    return s.render()


def pct(share):
    return f"{share * 100:.0f}%" if share >= 0.095 else f"{share * 100:.1f}%"


def activity(theme, data, motion):
    contrib = data["contributions"]
    active, longest = streaks(contrib["days"])
    langs = sorted(data["commit_languages"].items(), key=lambda kv: -kv[1])
    commits = sum(v for _, v in langs)
    top = [(n, v / commits) for n, v in langs[:5]]
    rest = 1 - sum(share for _, share in top)
    if rest > 0.005:
        top.append(("Other", rest))
    stats = [(f'{contrib["total"]:,}', "contributions"), (str(active), "active days"),
             (f"{longest} days", "longest streak")]
    label = ("Activity in the last year - " + "; ".join(f"{v} {n}" for v, n in stats)
             + f"; languages by {commits} public commits: " + ", ".join(f"{n} {pct(p)}" for n, p in top))
    rows = (len(top) + 2) // 3
    h = 524 + 48 * (rows - 1) + 64
    s = Svg(W, h, theme, label, motion)
    t = s.t
    s.card()
    section_head(s, "Activity", "last 12 months")

    first = dt.date.fromisoformat(contrib["days"][0][0])
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)
    step, cell = 14, 11
    cols = (dt.date.fromisoformat(contrib["days"][-1][0]) - start).days // 7 + 1
    x0 = (W - (cols * step - (step - cell))) / 2
    for day, level, _count in contrib["days"]:
        d = dt.date.fromisoformat(day)
        col, row = (d - start).days // 7, (d.weekday() + 1) % 7
        s.add(f'<rect x="{x0 + col * step:.1f}" y="{124 + row * step}" width="{cell}" height="{cell}" rx="2.5" '
              f'fill="{t["heat"][min(level, 4)]}"{s.anim("pop", 0.2 + col * 0.012)}/>')

    for i, (value, name) in enumerate(stats):
        x = PAD + i * 252
        s.add(f'<g{s.anim("fade", 0.6 + i * 0.12)}>')
        s.text(value, x, 302, 52, t["fg"], face="sans-bold")
        s.text(name, x, 342, 26, t["muted"], face="mono")
        s.add("</g>")

    s.add(f'<rect x="{PAD}" y="384" width="{W - 2 * PAD}" height="1" fill="{t["line"]}"/>')
    s.text("Languages", PAD, 438, 30, t["fg"], face="sans-semi")
    s.text(f"by {commits} public commits", W - PAD, 436, 26, t["muted"], face="mono", anchor="end")
    bar_w, x = W - 2 * PAD, float(PAD)
    s.add(f'<clipPath id="bar"><rect x="{PAD}" y="460" width="{bar_w}" height="14" rx="7"/></clipPath><g clip-path="url(#bar)">')
    for i, (name, share) in enumerate(top):
        seg = bar_w * share
        s.add(f'<rect x="{x:.1f}" y="460" width="{seg + 0.5:.1f}" height="14" fill="{LANG_COLORS.get(name, t["muted"])}"'
              f'{s.anim("grow", 0.8 + i * 0.1)}/>')
        x += seg
    s.add("</g>")
    for i, (name, share) in enumerate(top):
        x, y = PAD + (i % 3) * 252, 524 + (i // 3) * 48
        s.add(f'<circle cx="{x + 8}" cy="{y - 9}" r="8" fill="{LANG_COLORS.get(name, t["muted"])}"/>')
        nw = s.text(name, x + 26, y, 26, t["sub"])
        s.text(pct(share), x + 26 + nw + 10, y, 26, t["muted"], face="mono")
    return s.render()


def projects_head(theme, motion):
    s = Svg(W, 128, theme, "Projects", motion)
    s.card()
    section_head(s, "Projects", "selected work")
    return s.render()


def tile_lines(project, repo, wide):
    desc = project.get("description") or (repo or {}).get("description") or ""
    return desc, wrap(desc, 27, (W if wide else HALF) - 76, 2 if wide else 3)


def tile(theme, project, repo, wide, motion, slots):
    w = W if wide else HALF
    x0, maxw = 38, w - 76
    desc, lines = tile_lines(project, repo, wide)
    h = 236 + 38 * slots
    lang = project.get("lang") or (repo or {}).get("language") or ""
    pushed = (repo or {}).get("pushed_at", "")
    updated = dt.date.fromisoformat(pushed[:10]).strftime("%b %Y") if pushed else ""
    label = f'{project["name"]} - {project["category"]}: {desc}' + (f" ({lang})" if lang else "")
    s = Svg(w, h, theme, label, motion)
    t = s.t
    s.card()
    s.text(fit(project["category"].upper(), 26, maxw - 40, "mono"), x0, 62, 26, t["accent"], face="mono-medium")
    s.text("↗", w - x0, 62, 28, t["muted"], face="mono", anchor="end")
    s.text(fit(project["name"], 40, maxw), x0, 122, 40, t["fg"], face="sans-bold")
    for i, line in enumerate(lines):
        s.text(line, x0, 172 + 38 * i, 27, t["sub"])
    foot = h - 42
    room = maxw - (width(updated, 26, "mono") + 24 if updated else 0)
    if lang:
        dot = LANG_COLORS.get(lang)
        if dot:
            s.add(f'<circle cx="{x0 + 8}" cy="{foot - 9}" r="8" fill="{dot}"/>')
        s.text(fit(lang, 26, room - (26 if dot else 0), "mono"), x0 + (26 if dot else 0), foot, 26, t["sub"], face="mono")
    if updated:
        s.text(updated, w - x0, foot, 26, t["muted"], face="mono", anchor="end")
    return s.render()


def footer(theme, motion):
    s = Svg(W, 112, theme, f"{USER} - rebuilt daily from public GitHub data", motion)
    t = s.t
    s.card()
    s.text(USER, PAD, 70, 36, t["fg"], face="sans-bold")
    s.text("rebuilt daily from public data", W - PAD, 68, 26, t["muted"], face="mono", anchor="end")
    return s.render()


# ---------- README ----------

def picture(name, alt, width_pct="100%"):
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="assets/{name}-dark.svg">'
            f'<img src="assets/{name}-light.svg" width="{width_pct}" alt="{html.escape(alt)}"></picture>')


def alt_of(svg):
    return html.unescape(re.search(r'aria-label="([^"]*)"', svg).group(1))


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def layout(items):
    """Return (project, wide) pairs: wide tiles stand alone, others pair up; an unpaired tile goes wide."""
    out, pending = [], []
    for p in items:
        if p.get("wide"):
            if pending:
                out.append((pending.pop(), True))
            out.append((p, True))
        else:
            pending.append(p)
            if len(pending) == 2:
                out += [(q, False) for q in pending]
                pending = []
    out += [(q, True) for q in pending]
    return out


def build(data, motion):
    files, blocks = {}, {}
    for theme in THEMES:
        files[f"hero-{theme}.svg"] = hero(theme, data, motion)
        files[f"activity-{theme}.svg"] = activity(theme, data, motion)
        files[f"projects-{theme}.svg"] = projects_head(theme, motion)
        files[f"footer-{theme}.svg"] = footer(theme, motion)
    repos = {r["name"]: r for r in data["repos"]}
    profile = f"https://github.com/{USER}"
    blocks["hero"] = picture("hero", alt_of(files["hero-light.svg"]))
    blocks["activity"] = picture("activity", alt_of(files["activity-light.svg"]))
    blocks["footer"] = f'<a href="{profile}">' + picture("footer", alt_of(files["footer-light.svg"])) + "</a>"

    placed = layout(CONTENT["projects"])
    for project, _ in placed:
        if project["name"] not in repos:
            raise Stop(f"project {project['name']} is not a public repository of {USER}")
    slots, halves = {}, [p for p, wide in placed if not wide]
    for p, wide in placed:
        slots[p["name"]] = len(tile_lines(p, repos[p["name"]], wide)[1])
    for a, b in zip(halves[::2], halves[1::2]):  # paired tiles share a height
        slots[a["name"]] = slots[b["name"]] = max(slots[a["name"]], slots[b["name"]])
    rows, half = [], []
    for project, wide in placed:
        name = project["name"]
        key = f"tile-{slug(name)}"
        for theme in THEMES:
            files[f"{key}-{theme}.svg"] = tile(theme, project, repos[name], wide, motion, slots[name])
        link = f'<a href="{profile}/{name}">{picture(key, alt_of(files[f"{key}-light.svg"]), "100%" if wide else "50%")}</a>'
        if wide:
            rows.append(link)
        else:
            half.append(link)
            if len(half) == 2:
                rows.append("".join(half))
                half = []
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
