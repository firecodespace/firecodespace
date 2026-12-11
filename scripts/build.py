"""Build the profile: every SVG card in assets/generated/ and README.md.

    python3 scripts/build.py            # fetch fresh stats, then build
    python3 scripts/build.py --offline  # reuse profile/stats.json

Standard library only, so the daily workflow needs no installs. Text comes
from profile/content.json; live numbers (contributions, streaks, repos,
languages) come from GitHub and are cached in profile/stats.json.
GITHUB_TOKEN, when set, gives exact language byte counts via GraphQL.
"""

import base64
import datetime as dt
import html
import json
import os
import random
import re
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTENT = ROOT / "profile" / "content.json"
STATS = ROOT / "profile" / "stats.json"
OUT = ROOT / "assets" / "generated"
OUT_REL = "assets/generated"

# ---------------------------------------------------------------- palette --
# Taken from the logo: black tile, paper white, periwinkle.
INK = "#000000"
LINE = "#202329"
FAINT = "#14161A"
MUTED = "#8A909B"
SOFT = "#C6CAD2"
PAPER = "#F4F4F0"
PERI = "#CCDFFF"
PERI_MID = "#8FA9DA"
PERI_DEEP = "#4D6496"
LANG_RAMP = [PAPER, PERI, "#A9C0EE", PERI_MID, "#6E88BE", PERI_DEEP, "#34446A", "#262E45"]

SANS = "-apple-system,BlinkMacSystemFont,'Segoe UI','Helvetica Neue',Helvetica,Arial,sans-serif"
MONO = "ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace"

W = 880  # full-width card; half cards are 436 (two at 49% with a gap)
HALF = 436
R = 18   # corner radius


# ----------------------------------------------------------- text helpers --
def esc(s):
    return html.escape(str(s), quote=True)


def text_width(s, size, mono=False):
    if mono:
        return len(s) * size * 0.61
    w = 0.0
    for ch in s:
        if ch == " ":
            w += 0.28
        elif ch in "il.,:;'|!·":
            w += 0.27
        elif ch in "fjtr()-/":
            w += 0.36
        elif ch in "mwMW":
            w += 0.84
        elif ch.isupper() or ch.isdigit():
            w += 0.64
        else:
            w += 0.53
    return w * size


def wrap(s, max_w, size, mono=False):
    lines, cur = [], ""
    for word in s.split():
        trial = f"{cur} {word}".strip()
        if cur and text_width(trial, size, mono) > max_w:
            lines.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines


def T(x, y, s, size=14, fill=SOFT, weight=400, mono=False, ls=0, anchor="start", extra=""):
    fam = "m" if mono else "s"
    attrs = f'x="{x:g}" y="{y:g}" class="{fam}" font-size="{size}" fill="{fill}"'
    if weight != 400:
        attrs += f' font-weight="{weight}"'
    if ls:
        attrs += f' letter-spacing="{ls}"'
    if anchor != "start":
        attrs += f' text-anchor="{anchor}"'
    return f"<text {attrs} {extra}>{esc(s)}</text>"


def para(x, y, lines, size, lh, fill=SOFT, mono=False):
    return "".join(T(x, y + i * lh, ln, size, fill, mono=mono) for i, ln in enumerate(lines))


def kicker(x, y, s, fill=PERI, size=11):
    return T(x, y, s.upper(), size, fill, 500, mono=True, ls=2)


def svg(w, h, body, label, defs=""):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" '
        f'width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">'
        f"<title>{esc(label)}</title>"
        f"<style>.s{{font-family:{SANS}}}.m{{font-family:{MONO}}}text{{dominant-baseline:auto}}</style>"
        f"<defs><clipPath id=\"card\"><rect width=\"{w}\" height=\"{h}\" rx=\"{R}\"/></clipPath>{defs}</defs>"
        f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{R}" fill="{INK}"/>'
        f'<g clip-path="url(#card)">{body}</g>'
        f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{R}" fill="none" stroke="{LINE}"/>'
        "</svg>"
    )


def data_uri(rel):
    p = ROOT / rel
    mime = "image/png" if p.suffix == ".png" else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(p.read_bytes()).decode()}"


def image(x, y, w, h, rel, extra=""):
    return (f'<image x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="xMidYMid slice" '
            f'href="{data_uri(rel)}" {extra}/>')


def hline(x1, x2, y, color=LINE):
    return f'<line x1="{x1}" x2="{x2}" y1="{y}" y2="{y}" stroke="{color}"/>'


def arrow(x, y, color=PERI, size=15):
    return T(x, y, "↗", size, color, anchor="end")


def write(name, content):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / name).write_text(content, encoding="utf-8")
    return f"{OUT_REL}/{name}"


# ------------------------------------------------------------------ stats --
def http(url, token=None, data=None):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "profile-readme-builder"})
    if token:
        req.add_header("Authorization", f"bearer {token}")
    if data:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def contributions(user):
    page = http(f"https://github.com/users/{user}/contributions")
    total = int(re.search(r"([\d,]+)\s+contributions?\s+in the last year", page, re.S).group(1).replace(",", ""))
    ids = dict(re.findall(r'data-date="(\d{4}-\d\d-\d\d)"\s+id="([^"]+)"', page))
    ids = {v: k for k, v in ids.items()} if ids else {}
    if not ids:  # attribute order differs
        ids = {i: d for i, d in re.findall(r'id="(contribution-day-component-[^"]+)"[^>]*data-date="([^"]+)"', page)}
    counts = {}
    for cid, tip in re.findall(r'<tool-tip[^>]*for="([^"]+)"[^>]*>([^<]*)', page):
        if cid in ids:
            m = re.match(r"(\d+)", tip.strip())
            counts[ids[cid]] = int(m.group(1)) if m else 0
    days = sorted(counts)
    longest = run = 0
    for d in days:
        run = run + 1 if counts[d] else 0
        longest = max(longest, run)
    current = 0
    for d in reversed(days):
        if counts[d]:
            current += 1
        elif current or d != days[-1]:  # today may still be empty
            break
    return {
        "contributions": total,
        "active_days": sum(1 for d in days if counts[d]),
        "longest_streak": longest,
        "current_streak": current,
        "best_day": max(counts.values()) if counts else 0,
    }


def repos_graphql(user, token):
    q = """query($u:String!){user(login:$u){followers{totalCount}
      repositories(ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC,first:100){totalCount
      nodes{stargazerCount languages(first:12,orderBy:{field:SIZE,direction:DESC}){edges{size node{name}}}}}}}"""
    d = json.loads(http("https://api.github.com/graphql", token,
                        json.dumps({"query": q, "variables": {"u": user}}).encode()))["data"]["user"]
    langs = {}
    for n in d["repositories"]["nodes"]:
        for e in n["languages"]["edges"]:
            langs[e["node"]["name"]] = langs.get(e["node"]["name"], 0) + e["size"]
    return {
        "followers": d["followers"]["totalCount"],
        "repos": d["repositories"]["totalCount"],
        "stars": sum(n["stargazerCount"] for n in d["repositories"]["nodes"]),
        "languages": langs,
        "languages_exact": True,
    }


def repos_rest(user):
    u = json.loads(http(f"https://api.github.com/users/{user}"))
    rs = json.loads(http(f"https://api.github.com/users/{user}/repos?per_page=100"))
    own = [r for r in rs if not r["fork"]]
    langs = {}
    for r in own:  # approximate: weight each repo's main language by repo size
        if r["language"]:
            langs[r["language"]] = langs.get(r["language"], 0) + max(r["size"], 1)
    return {"followers": u["followers"], "repos": len(own),
            "stars": sum(r["stargazers_count"] for r in own), "languages": langs, "languages_exact": False}


def search_count(kind, q, token):
    url = f"https://api.github.com/search/{kind}?q={q}&per_page=100"
    return json.loads(http(url, token))


def activity(user, token):
    """Public pull requests, commits and outside repos, from GitHub search (real counts)."""
    prs = search_count("issues", f"author:{user}+type:pr", token)
    merged = search_count("issues", f"author:{user}+type:pr+is:merged", token)
    commits = search_count("commits", f"author:{user}", token)
    ext_commits = search_count("commits", f"author:{user}+-user:{user}", token)
    ext_prs = search_count("issues", f"author:{user}+type:pr+-user:{user}", token)
    outside = {i["repository"]["full_name"] for i in ext_commits["items"]}
    outside |= {i["repository_url"].split("/repos/")[1] for i in ext_prs["items"]}
    return {
        "pull_requests": prs["total_count"],
        "merged_prs": merged["total_count"],
        "commits": commits["total_count"],
        "outside_commits": ext_commits["total_count"],
        "outside_repos": len(outside),
        "outside_repo_names": sorted(outside),
    }


# Banner cells: content.json "banner_stats" picks four of these keys.
BANNER_STATS = {
    "contributions": ("{:,}", "contributions"),
    "longest_streak": ("{} d", "longest streak"),
    "current_streak": ("{} d", "current streak"),
    "active_days": ("{}", "active days"),
    "commits": ("{:,}", "public commits"),
    "pull_requests": ("{}", "pull requests"),
    "merged_prs": ("{}", "merged prs"),
    "outside_repos": ("{}", "open-source repos"),
    "outside_commits": ("{}", "open-source commits"),
    "repos": ("{}", "public repos"),
    "stars": ("{}", "stars earned"),
    "followers": ("{}", "followers"),
}


def load_stats(user, offline):
    cached = json.loads(STATS.read_text()) if STATS.exists() else {}
    if offline:
        return cached
    stats = dict(cached)
    token = os.environ.get("GITHUB_TOKEN")
    try:
        stats.update(contributions(user))
    except Exception as e:  # keep yesterday's numbers rather than fail
        print("contributions: using cache:", e, file=sys.stderr)
    try:
        stats.update(activity(user, token))
    except Exception as e:
        print("activity: using cache:", e, file=sys.stderr)
    try:
        stats.update(repos_graphql(user, token) if token else repos_rest(user))
    except Exception as e:
        print("repos: using cache:", e, file=sys.stderr)
    stats["updated"] = dt.date.today().isoformat()
    STATS.write_text(json.dumps(stats, indent=2, ensure_ascii=False) + "\n")
    return stats


# ------------------------------------------------------------- components --
def stars_field(x0, y0, x1, y1, n, seed):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        x, y = rnd.uniform(x0, x1), rnd.uniform(y0, y1)
        r = rnd.choice([0.6, 0.8, 0.8, 1.1, 1.4])
        op = rnd.uniform(0.15, 0.45)
        anim = ""
        if i % 6 == 0:
            d = rnd.uniform(3, 7)
            anim = (f'<animate attributeName="opacity" values="{op:.2f};{min(op * 2.4, .9):.2f};{op:.2f}" '
                    f'dur="{d:.1f}s" begin="{rnd.uniform(0, 4):.1f}s" repeatCount="indefinite"/>')
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" fill="{PERI}" opacity="{op:.2f}">{anim}</circle>')
    return "".join(out)


def banner(c, s):
    p = c["person"]
    h = 300
    x = 336
    b = [image(0, 0, h, h, "assets/img/logo-tile.png")]
    b.append(stars_field(620, 12, W - 16, 104, 30, 7))
    b.append(kicker(x, 66, p["role"], size=12))
    b.append(T(x - 3, 126, p["name"], 58, PAPER, 700, ls=-1.6))
    b.append(f'<text x="{x}" y="160" class="m" font-size="15"><tspan fill="{PERI}">@{esc(p["handle"])}</tspan>'
             f'<tspan fill="{MUTED}">  ·  yashbendersh.com</tspan></text>')
    b.append(T(x, 197, p["tagline"], 17, SOFT))
    tw = text_width(p["tagline"], 17)
    b.append(f'<rect x="{x + tw + 4:.0f}" y="183" width="9" height="17" fill="{PERI}">'
             '<animate attributeName="opacity" values="1;1;0;0" keyTimes="0;.5;.5;1" dur="1.1s" repeatCount="indefinite"/></rect>')
    b.append(hline(x, W - 32, 224))
    keys = c.get("banner_stats", ["contributions", "longest_streak", "commits", "outside_repos"])
    cells = [(BANNER_STATS[k][0].format(s.get(k, 0)), BANNER_STATS[k][1]) for k in keys[:4]]
    cw = (W - 32 - x) / 4
    for i, (v, lab) in enumerate(cells):
        cx = x + i * cw
        if i:
            b.append(f'<line x1="{cx - 14:.0f}" x2="{cx - 14:.0f}" y1="240" y2="280" stroke="{LINE}"/>')
        b.append(T(cx, 263, v, 25, PAPER, 600, ls=-0.4))
        b.append(T(cx, 282, lab.upper(), 9.5, MUTED, mono=True, ls=1.3))
    return svg(W, h, "".join(b), f'{p["name"]} (@{p["handle"]}), {p["role"]}. {p["tagline"]}')


def pill(label):
    size = 12.5
    w = round(text_width(label, size, True) + 52)
    h = 34
    body = (T(18, 21.5, label, size, SOFT, mono=True) + T(w - 16, 22, "↗", 13, PERI, anchor="end"))
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">'
            f"<style>.m{{font-family:{MONO}}}.s{{font-family:{SANS}}}</style>"
            f'<rect x=".5" y=".5" width="{w - 1}" height="{h - 1}" rx="{h / 2}" fill="{INK}" stroke="{LINE}"/>{body}</svg>'), w


def section(num, title, note):
    h = 58
    b = (T(26, 36, num, 13, PERI, 500, mono=True, ls=1) + T(62, 37, title, 19, PAPER, 650, ls=-0.2)
         + T(W - 26, 36, note.upper(), 10, MUTED, mono=True, ls=1.6, anchor="end"))
    return svg(W, h, b, f"{num} {title}")


def rich_line(x, y, s, size, base, accent, weight=600):
    parts = re.split(r"(\{[^}]+\})", s)
    spans = "".join(
        f'<tspan fill="{accent}">{esc(p[1:-1])}</tspan>' if p.startswith("{") else esc(p) for p in parts if p)
    return f'<text x="{x}" y="{y}" class="s" font-size="{size}" font-weight="{weight}" fill="{base}" letter-spacing="-0.6">{spans}</text>'


def intro(c):
    it = c["intro"]
    pad = 36
    b = []
    for i, ln in enumerate(it["headline"]):
        b.append(rich_line(pad, 70 + i * 40, ln, 31, PAPER, PERI))
    top = 70 + len(it["headline"]) * 40 + 4
    b.append(hline(pad, W - pad, top))
    gap = 30
    cw = (W - 2 * pad - 2 * gap) / 3
    deepest = 0
    for i, col in enumerate(it["columns"]):
        cx = pad + i * (cw + gap)
        b.append(T(cx, top + 38, f"0{i + 1}", 11, PERI, 500, mono=True))
        b.append(T(cx + 28, top + 38, col["label"].upper(), 11, MUTED, 500, mono=True, ls=2))
        lines = wrap(col["text"], cw, 14.5)
        b.append(para(cx, top + 68, lines, 14.5, 23))
        deepest = max(deepest, top + 68 + (len(lines) - 1) * 23)
    h = round(deepest + 38)
    return svg(W, h, "".join(b), "About: " + " ".join(col["text"] for col in it["columns"]))


def metric_row(x, y, metrics, col_w, vsize=24, label_w=None):
    out = []
    for i, m in enumerate(metrics):
        mx = x + i * col_w
        out.append(T(mx, y, m["value"], vsize, PAPER, 650, ls=-0.5))
        lines = wrap(m["label"], label_w or col_w - 18, 10.5, mono=True)
        out.append(para(mx, y + 20, [l.upper() for l in lines], 9.5, 14, MUTED, mono=True))
    return "".join(out)


def mint_art(w, h):
    """Memory graph: subjects as clusters, a query pulling its nearest notes."""
    rnd = random.Random(42)
    clusters = [(w * .30, h * .30, "research", 9), (w * .70, h * .36, "projects", 8),
                (w * .36, h * .74, "people", 7), (w * .74, h * .76, "notes", 6)]
    edges, nodes, labels = [], [], []
    pts = []
    for cx, cy, name, n in clusters:
        cpts = [(cx + rnd.gauss(0, 26), cy + rnd.gauss(0, 20)) for _ in range(n)]
        pts.append(cpts)
        for i, a in enumerate(cpts):
            for bpt in cpts[i + 1:]:
                if rnd.random() < .35:
                    edges.append((a, bpt, .28))
        labels.append(T(cx, cy + (54 if cy > h / 2 else -46), name, 10, MUTED, mono=True, ls=1.5, anchor="middle"))
        for (px, py) in cpts:
            r = rnd.choice([2.2, 3, 3, 4, 5.2])
            nodes.append(f'<circle cx="{px:.1f}" cy="{py:.1f}" r="{r}" fill="{PERI if r > 3 else PERI_MID}"/>')
    for ca, cb in [(0, 1), (0, 2), (1, 3), (2, 3)]:
        edges.append((pts[ca][0], pts[cb][0], .18))
    qx, qy = w * .52, h * .53
    hits = [pts[0][1], pts[0][3], pts[1][2]]
    out = [f'<pattern id="grid" width="22" height="22" patternUnits="userSpaceOnUse">'
           f'<circle cx="1" cy="1" r=".8" fill="{FAINT}"/></pattern>',
           f'<rect width="{w}" height="{h}" fill="url(#grid)"/>']
    out += [f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" stroke="{PERI_DEEP}" stroke-opacity="{o}"/>'
            for a, b, o in edges]
    for hx, hy in hits:
        out.append(f'<line x1="{qx:.1f}" y1="{qy:.1f}" x2="{hx:.1f}" y2="{hy:.1f}" stroke="{PAPER}" '
                   f'stroke-width="1.2" stroke-dasharray="3 4"><animate attributeName="stroke-dashoffset" '
                   f'values="14;0" dur="1.4s" repeatCount="indefinite"/></line>')
        out.append(f'<circle cx="{hx:.1f}" cy="{hy:.1f}" r="8" fill="none" stroke="{PAPER}" stroke-opacity=".5"/>')
    out += nodes + labels
    out.append(f'<circle cx="{qx:.1f}" cy="{qy:.1f}" r="7" fill="{PAPER}"/>'
               f'<circle cx="{qx:.1f}" cy="{qy:.1f}" r="7" fill="none" stroke="{PAPER}">'
               '<animate attributeName="r" values="7;22" dur="2.4s" repeatCount="indefinite"/>'
               '<animate attributeName="stroke-opacity" values=".7;0" dur="2.4s" repeatCount="indefinite"/></circle>')
    out.append(T(qx + 16, qy + 24, "query · 5 ms", 10, PAPER, mono=True, ls=1))
    return "".join(out)


def featured(c):
    f = c["featured"]
    h = 360
    art_w = 372
    x = art_w + 36
    tw = W - x - 34
    b = [f'<g>{mint_art(art_w, h)}</g>',
         f'<line x1="{art_w}" x2="{art_w}" y1="0" y2="{h}" stroke="{LINE}"/>',
         kicker(x, 50, f["kicker"]),
         T(x - 2, 96, f["title"], 42, PAPER, 700, ls=-1.2),
         T(x, 124, f["subtitle"], 16, PERI_MID, 500)]
    lines = wrap(f["text"], tw, 14.5)
    b.append(para(x, 160, lines, 14.5, 23))
    my = 160 + len(lines) * 23 + 30
    b.append(metric_row(x, my, f["metrics"], tw / 3))
    b.append(hline(x, W - 34, h - 50))
    b.append(T(x, h - 24, f["stack"], 11.5, MUTED, mono=True))
    b.append(arrow(W - 34, h - 22))
    return svg(W, h, "".join(b), f'{f["title"]}: {f["subtitle"]}. {f["text"]}')


def arm_art(w, h):
    """Line drawing of a UR3-style arm reaching for a block along a planned path."""
    bx, by = w * .30, h * .86
    s = [f'<pattern id="grid2" width="20" height="20" patternUnits="userSpaceOnUse">'
         f'<circle cx="1" cy="1" r=".8" fill="{FAINT}"/></pattern><rect width="{w}" height="{h}" fill="url(#grid2)"/>']
    for i in range(7):  # floor perspective lines
        y = by + 2 + i * i * 1.6
        s.append(hline(20, w - 20, y, LINE))
    j1 = (bx, by - 28)
    j2 = (bx + 30, by - 104)
    j3 = (bx + 128, by - 126)
    j4 = (bx + 150, by - 82)
    s.append(f'<rect x="{bx - 30}" y="{by - 14}" width="60" height="14" rx="3" fill="{INK}" stroke="{PERI}"/>')
    s.append(f'<rect x="{bx - 14}" y="{by - 34}" width="28" height="22" rx="4" fill="{INK}" stroke="{PERI}"/>')
    for a, b2, wd in [(j1, j2, 15), (j2, j3, 12), (j3, j4, 9)]:
        s.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b2[0]}" y2="{b2[1]}" stroke="{PERI}" stroke-width="{wd}" stroke-linecap="round"/>')
        s.append(f'<line x1="{a[0]}" y1="{a[1]}" x2="{b2[0]}" y2="{b2[1]}" stroke="{INK}" stroke-width="{wd - 4}" stroke-linecap="round"/>')
    for (px, py), r in [(j1, 11), (j2, 10), (j3, 8)]:
        s.append(f'<circle cx="{px}" cy="{py}" r="{r}" fill="{INK}" stroke="{PAPER}" stroke-width="2"/>'
                 f'<circle cx="{px}" cy="{py}" r="{r / 3:.1f}" fill="{PAPER}"/>')
    gx, gy = j4
    s.append(f'<path d="M{gx - 8} {gy} v12 M{gx + 8} {gy} v12 M{gx - 8} {gy} h16" stroke="{PAPER}" stroke-width="2.4" fill="none" stroke-linecap="round"/>')
    tx, ty = w * .80, by - 18
    s.append(f'<path d="M{gx} {gy + 16} C {gx + 30} {gy + 60}, {tx - 40} {ty - 70}, {tx} {ty - 10}" fill="none" '
             f'stroke="{PERI_MID}" stroke-width="1.4" stroke-dasharray="4 5"><animate attributeName="stroke-dashoffset" values="18;0" dur="1.2s" repeatCount="indefinite"/></path>')
    s.append(f'<rect x="{tx - 13}" y="{ty - 8}" width="26" height="26" rx="3" fill="{PERI}"/>')
    s.append(f'<rect x="{tx - 21}" y="{ty - 16}" width="42" height="42" rx="6" fill="none" stroke="{PAPER}" stroke-opacity=".5" stroke-dasharray="3 3"/>')
    s.append(T(w - 22, 30, '"place the cube on the left pad"', 11, SOFT, mono=True, anchor="end"))
    s.append(T(w - 22, 48, "→ plan · 4 tool calls", 10, MUTED, mono=True, anchor="end"))
    return "".join(s)


def project_card(p):
    w, h = HALF, 500
    ih = 220
    pad = 26
    b = []
    if p["image"] == "@arm":
        b.append(f'<clipPath id="art"><rect width="{w}" height="{ih}"/></clipPath><g clip-path="url(#art)">{arm_art(w, ih)}</g>')
    else:
        b.append(image(0, 0, w, ih, p["image"]))
    b.append(f'<rect y="{ih - 70}" width="{w}" height="71" fill="url(#fade)"/>')
    b.append(kicker(pad, ih + 32, p["kicker"], size=10.5))
    b.append(T(pad - 1, ih + 66, p["title"], 25, PAPER, 700, ls=-0.6))
    lines = wrap(p["text"], w - 2 * pad, 14)
    if len(lines) > 3:
        print(f'warning: {p["title"]} text runs to {len(lines)} lines; 3 fit', file=sys.stderr)
    b.append(para(pad, ih + 96, lines, 14, 21.5))
    b.append(metric_row(pad, h - 92, p["metrics"], (w - 2 * pad) / 2, vsize=22))
    b.append(hline(pad, w - pad, h - 46))
    b.append(T(pad, h - 20, p["stack"], 11, MUTED, mono=True))
    b.append(arrow(w - pad, h - 18))
    fade = (f'<linearGradient id="fade" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="{INK}" stop-opacity="0"/>'
            f'<stop offset="1" stop-color="{INK}"/></linearGradient>')
    return svg(w, h, "".join(b), f'{p["title"]}: {p["text"]}', fade)


def mini_card(a, i):
    w, h = HALF, 100
    b = [T(24, 40, f"0{i}", 11, PERI, 500, mono=True),
         T(52, 41, a["title"], 17, PAPER, 650, ls=-0.3),
         arrow(w - 22, 40, MUTED, 14),
         T(52, 64, a["text"], 13, SOFT),
         T(52, 84, a["stack"].upper(), 9.5, MUTED, mono=True, ls=1.2)]
    return svg(w, h, "".join(b), f'{a["title"]}: {a["text"]}')


def bars_figure(x, y, w, bars, step=46):
    out = [T(x, y, "BEFORE → AFTER", 9.5, MUTED, mono=True, ls=1.4),
           f'<rect x="{x + w - 128}" y="{y - 8}" width="9" height="9" rx="2" fill="#2A3346"/>',
           T(x + w - 114, y, "ORIGINAL", 9.5, MUTED, mono=True, ls=1),
           f'<rect x="{x + w - 52}" y="{y - 8}" width="9" height="9" rx="2" fill="{PERI}"/>',
           T(x + w - 38, y, "MINT", 9.5, MUTED, mono=True, ls=1)]
    lab_w = 74
    bw = w - lab_w - 44
    for i, bar in enumerate(bars):
        by = y + 30 + i * step
        out.append(T(x, by + 13, bar["label"], 11, SOFT, mono=True))
        out.append(f'<rect x="{x + lab_w}" y="{by}" width="{bw}" height="16" rx="3" fill="{FAINT}"/>')
        out.append(f'<rect x="{x + lab_w}" y="{by}" width="{bw * bar["before"]:.1f}" height="7" rx="2" fill="#2A3346"/>')
        # final width in the attribute, so viewers without SVG animation still show the bar
        out.append(f'<rect x="{x + lab_w}" y="{by + 9}" width="{bw * bar["after"]:.1f}" height="7" rx="2" fill="{PERI}">'
                   f'<animate attributeName="width" from="0" to="{bw * bar["after"]:.1f}" dur="1.4s" begin="{.15 * i:.2f}s" '
                   'calcMode="spline" keyTimes="0;1" keySplines=".2 .8 .2 1"/></rect>')
        out.append(T(x + w, by + 7, f'{bar["before"]:.2f}', 9.5, MUTED, mono=True, anchor="end"))
        out.append(T(x + w, by + 17, f'{bar["after"]:.2f}', 10.5, PAPER, 600, mono=True, anchor="end"))
    return "".join(out)


def research_card(r):
    pad = 34
    fig_w = 360
    fx = W - pad - fig_w
    tw = fx - pad - 34
    b = [kicker(pad, 50, r["kicker"], size=10.5)]
    tl = wrap(r["title"], tw, 26)
    for i, ln in enumerate(tl):
        b.append(T(pad - 1, 90 + i * 32, ln, 26, PAPER, 700, ls=-0.7))
    y = 90 + (len(tl) - 1) * 32 + 28
    b.append(T(pad, y, r["subtitle"], 15, PERI_MID, 500))
    lines = wrap(r["abstract"], tw, 13.8)
    b.append(para(pad, y + 34, lines, 13.8, 21.5))
    y = y + 34 + len(lines) * 21.5 + 18
    if r.get("metrics"):
        b.append(metric_row(pad, y + 10, r["metrics"], tw / len(r["metrics"]), vsize=23))
        y += 58
    h = round(max(y + 54, 380))
    b.append(hline(pad, W - pad, h - 46))
    b.append(T(pad, h - 20, r["note"], 11, MUTED, mono=True))
    b.append(arrow(W - pad, h - 18))
    fy = 44
    fh = h - 46 - fy - 22
    b.append(f'<rect x="{fx}" y="{fy}" width="{fig_w}" height="{fh}" rx="12" fill="{INK}" stroke="{LINE}"/>')
    if r["figure"] == "@bars":
        b.append(bars_figure(fx + 22, fy + 34, fig_w - 44, r["bars"], step=(fh - 80) / len(r["bars"])))
    elif r["figure"] == "@f1":
        b.append(f1_figure(fx + 22, fy + 34, fig_w - 44, fh - 34, r))
    else:
        b.append(f'<clipPath id="fig"><rect x="{fx + 1}" y="{fy + 1}" width="{fig_w - 2}" height="{fh - 2}" rx="11"/></clipPath>')
        b.append(f'<g clip-path="url(#fig)">{image(fx, fy, fig_w, fh, r["figure"])}</g>')
    return svg(W, h, "".join(b), f'{r["title"]}: {r["abstract"]}')


def f1_figure(x, y, w, h, r):
    """Per-video F1, sorted, with the run mean and the target the research is chasing."""
    vals, mean, target = r["f1"], r["f1_mean"], r["f1_target"]
    top = 0.45
    out = [T(x, y, f"F1 PER VIDEO · TVSUM · {len(vals)} VIDEOS", 9.5, MUTED, mono=True, ls=1.4)]
    cy, ch = y + 22, h - 58
    base = cy + ch
    step = w / len(vals)
    for i, v in enumerate(vals):
        bh = ch * v / top
        fill = PERI if v >= target else PERI_DEEP
        out.append(f'<rect x="{x + i * step + 0.6:.1f}" y="{base - bh:.1f}" width="{step - 1.4:.1f}" height="{bh:.1f}" rx="1" fill="{fill}"/>')
    for val, label, dash, col in [(target, f"target {target:.3f}", "2 3", PAPER), (mean, f"mean {mean:.3f}", "6 4", PERI_MID)]:
        ly = base - ch * val / top
        out.append(f'<line x1="{x}" x2="{x + w}" y1="{ly:.1f}" y2="{ly:.1f}" stroke="{col}" stroke-dasharray="{dash}" stroke-opacity=".8"/>')
    out.append(hline(x, x + w, base, LINE))
    above = sum(v >= target for v in vals)
    ty = base - ch * target / top
    out.append(T(x + w, ty - 6, f"target {target:.3f}", 9.5, PAPER, mono=True, anchor="end"))
    out.append(T(x + w, base - ch * mean / top + 14, f"mean {mean:.3f}", 9.5, PERI_MID, mono=True, anchor="end"))
    out.append(f'<rect x="{x}" y="{base + 16}" width="9" height="9" rx="2" fill="{PERI}"/>')
    out.append(T(x + 14, base + 24, f"{above} AT OR ABOVE TARGET", 9.5, MUTED, mono=True, ls=1))
    out.append(f'<rect x="{x + 178}" y="{base + 16}" width="9" height="9" rx="2" fill="{PERI_DEEP}"/>')
    out.append(T(x + 192, base + 24, "BELOW", 9.5, MUTED, mono=True, ls=1))
    return "".join(out)


TILE_W, TILE_H = 248, 132
DIM = "#263149"


def tile_viz(v, x, y, w):
    kind = v.get("type", "none")
    out = []
    if kind == "ratio":
        n, of = v["n"], v["of"]
        if of <= 12:
            gap = 6
            sz = min(14, (w - gap * (of - 1)) / of)
            for i in range(of):
                out.append(f'<rect x="{x + i * (sz + gap):.1f}" y="{y}" width="{sz:.1f}" height="{sz:.1f}" rx="3" fill="{PERI if i < n else DIM}"/>')
        else:
            step = w / of
            for i in range(of):
                out.append(f'<rect x="{x + i * step:.1f}" y="{y}" width="{max(step - 2, 1.5):.1f}" height="12" rx="1" fill="{PERI if i < n else DIM}"/>')
    elif kind == "delta":
        b, a = v["before"], v["after"]
        out.append(f'<rect x="{x}" y="{y}" width="{w}" height="5" rx="2.5" fill="{FAINT}"/>')
        out.append(f'<rect x="{x}" y="{y}" width="{w * b:.1f}" height="5" rx="2.5" fill="{DIM}"/>')
        out.append(f'<rect x="{x}" y="{y + 8}" width="{w}" height="5" rx="2.5" fill="{FAINT}"/>')
        out.append(f'<rect x="{x}" y="{y + 8}" width="{w * a:.1f}" height="5" rx="2.5" fill="{PERI}"/>')
    elif kind == "progress":
        val, tgt = v["value"], v["target"]
        scale = w / (tgt * 1.25)
        out.append(f'<rect x="{x}" y="{y + 3}" width="{w}" height="7" rx="3.5" fill="{FAINT}"/>')
        out.append(f'<rect x="{x}" y="{y + 3}" width="{val * scale:.1f}" height="7" rx="3.5" fill="{PERI}"/>')
        tx = x + tgt * scale
        out.append(f'<line x1="{tx:.1f}" x2="{tx:.1f}" y1="{y - 2}" y2="{y + 15}" stroke="{PAPER}" stroke-width="1.5"/>')
    else:
        out.append(f'<line x1="{x}" x2="{x + 28}" y1="{y + 6}" y2="{y + 6}" stroke="{PERI}" stroke-width="2" stroke-linecap="round"/>')
    return "".join(out)


def milestone_tile(m):
    w, h = TILE_W, TILE_H
    pad = 20
    size = 32 if len(m["value"]) <= 6 else 26
    b = [kicker(pad, 32, m["date"], size=10),
         T(pad - 1, 74, m["value"], size, PAPER, 700, ls=-0.8),
         T(pad, 94, m["unit"].upper(), 9.5, MUTED, mono=True, ls=1.2),
         tile_viz(m.get("viz", {}), pad, 108, w - 2 * pad)]
    return svg(w, h, "".join(b), f'{m["date"]}: {m["value"]} {m["unit"]}')


def rich(text):
    return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", esc(text))


def milestones_table(c):
    rows = ['<table>', '<thead><tr><th width="252" align="left">Result</th>'
            '<th align="left">What I built and measured</th></tr></thead>', '<tbody>']
    for i, m in enumerate(c["milestones"]):
        tile = img(write(f"milestone-{i}.svg", milestone_tile(m)), f'{m["value"]} {m["unit"]}', width=TILE_W)
        links = " &nbsp;·&nbsp; ".join(f'<a href="{l["url"]}">{esc(l["label"])}&nbsp;↗</a>' for l in m["links"])
        rows.append(f'<tr>\n<td width="252">{tile}</td>\n<td><b>{esc(m["project"])}</b><br>\n'
                    f'{rich(m["text"])}<br>\n<sub>{links}</sub></td>\n</tr>')
    rows += ['</tbody>', '</table>']
    return "\n".join(rows)


def languages(s, hidden):
    # Build files, markup and notebook outputs inflate byte counts; content.json lists what to hide.
    langs = sorted(((k, v) for k, v in s.get("languages", {}).items() if k not in hidden),
                   key=lambda kv: -kv[1])
    total = sum(v for _, v in langs) or 1
    top = langs[:7]
    rest = total - sum(v for _, v in top)
    if rest > 0:
        top.append(("Other", rest))
    pad = 30
    h = 128
    note = "by bytes of code" if s.get("languages_exact") else "by repository size"
    b = [kicker(pad, 42, "Languages"), T(W - pad, 42, f"{note} · own public repos".upper(), 9.5, MUTED, mono=True, ls=1.4, anchor="end")]
    bw = W - 2 * pad
    x = pad
    segs = []
    for i, (name, v) in enumerate(top):
        sw = bw * v / total
        segs.append(f'<rect x="{x:.1f}" y="60" width="{max(sw - 2, 1):.1f}" height="10" fill="{LANG_RAMP[min(i, 7)]}"/>')
        x += sw
    b.append(f'<clipPath id="bar"><rect x="{pad}" y="60" width="{bw}" height="10" rx="5"/></clipPath><g clip-path="url(#bar)">{"".join(segs)}</g>')
    lx = pad
    for i, (name, v) in enumerate(top):
        label = f"{name} {100 * v / total:.1f}%"
        b.append(f'<rect x="{lx}" y="90" width="9" height="9" rx="2" fill="{LANG_RAMP[min(i, 7)]}"/>')
        b.append(T(lx + 15, 99, label, 11.5, SOFT, mono=True))
        lx += 15 + text_width(label, 11.5, True) + 22
    return svg(W, h, "".join(b), "Languages: " + ", ".join(f"{n} {100 * v / total:.0f}%" for n, v in top))


def footer(c, s):
    p = c["person"]
    h = 96
    b = [T(W / 2, 46, p["motto"], 20, PAPER, 600, anchor="middle", ls=-0.2),
         T(W / 2, 70, f'{p["motto_en"]}   ·   refreshed {s.get("updated", "")}'.upper(), 9.5, MUTED, mono=True, ls=1.6, anchor="middle")]
    return svg(W, h, "".join(b), f'{p["motto"]} ({p["motto_en"]})')


# ----------------------------------------------------------------- README --
def img(src, alt, width=None, href=None, height=None):
    a = f' width="{width}"' if width else ""
    a += f' height="{height}"' if height else ""
    tag = f'<img src="{src}" alt="{esc(alt)}"{a}>'
    return f'<a href="{href}">{tag}</a>' if href else tag


def build(offline=False):
    c = json.loads(CONTENT.read_text(encoding="utf-8"))
    user = c["person"]["handle"]
    s = load_stats(user, offline)
    md = ["<!-- Generated by scripts/build.py from profile/content.json. Edit those, not this file. -->", ""]

    md.append('<div align="center">')
    md.append(img(write("banner.svg", banner(c, s)), f'{c["person"]["name"]}, {c["person"]["role"]}', "100%",
                  f"https://github.com/{user}"))
    md.append("<br><br>")
    pills = []
    for i, l in enumerate(c["links"]):
        svgtxt, w = pill(l["label"])
        pills.append(img(write(f"link-{i}.svg", svgtxt), l["label"], height=34, href=l["url"]))
    md.append("&nbsp;".join(pills))
    md.append("</div>\n")

    def sec(n, title, note):
        md.append("<br>\n")
        md.append(img(write(f"section-{n}.svg", section(n, title, note)), title, "100%"))
        md.append("")

    sec("01", "About", "who · what · why")
    md.append(img(write("intro.svg", intro(c)), "About Yash", "100%"))
    md.append("")

    sec("02", "Projects", "selected work")
    f = c["featured"]
    md.append(img(write("project-featured.svg", featured(c)), f'{f["title"]}: {f["subtitle"]}', "100%", f["url"]))
    md.append("")
    projs = c["projects"]
    for i in range(0, len(projs), 2):
        row = [img(write(f'project-{p["slug"]}.svg', project_card(p)), p["title"], "49%", p["url"]) for p in projs[i:i + 2]]
        md.append("<p>\n" + "\n".join(row) + "\n</p>\n")
    also = c["also"]
    md.append("<p>\n" + "\n".join(
        img(write(f"also-{i}.svg", mini_card(a, i + 1)), a["title"], "49%", a["url"]) for i, a in enumerate(also)) + "\n</p>\n")

    sec("03", "Research", "questions i'm chasing")
    for r in c["research"]:
        md.append(img(write(f'research-{r["slug"]}.svg', research_card(r)), r["title"], "100%", r["url"]))
        md.append("")

    sec("04", "Milestones", "results with evidence")
    if c.get("milestones_intro"):
        md.append(f'<p><sub>{esc(c["milestones_intro"])}</sub></p>\n')
    md.append(milestones_table(c))
    md.append("")

    sec("05", "Stack", "tools i reach for")
    md.append('<p align="center">')
    md.append(f'  <img src="https://skillicons.dev/icons?i={c["stack_icons"]}&theme=dark&perline=9" alt="Tech stack">')
    md.append("</p>\n")
    md.append(img(write("languages.svg", languages(s, set(c.get("hide_languages", [])))), "Languages", "100%"))
    md.append("")

    sec("06", "Activity", "the last twelve months")
    base = f"https://raw.githubusercontent.com/{user}/{user}/output"
    md.append('<picture>')
    md.append(f'  <source media="(prefers-color-scheme: dark)" srcset="{base}/github-snake-dark.svg">')
    md.append(f'  <img src="{base}/github-snake.svg" alt="Contribution graph being eaten by a snake" width="100%">')
    md.append("</picture>\n")

    md.append("<br>\n")
    md.append(img(write("footer.svg", footer(c, s)), c["person"]["motto_en"], "100%"))
    md.append("")
    (ROOT / "README.md").write_text("\n".join(md), encoding="utf-8")
    print("built", len(list(OUT.glob("*.svg"))), "svgs;", {k: s.get(k) for k in ("contributions", "repos", "updated")})


if __name__ == "__main__":
    build(offline="--offline" in sys.argv)
