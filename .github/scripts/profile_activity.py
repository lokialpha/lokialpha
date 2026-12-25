"""Generate the two GitHub profile calendars from a single rolling window."""

import json
import subprocess
import time
from calendar import month_abbr
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from pathlib import Path
from xml.etree import ElementTree

ASSETS = Path(__file__).resolve().parents[2] / "assets"
DAYS = 365
LEVELS = ("NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE")
COLORS = ("#2b2747", "#48376d", "#7752ba", "#ac83f9", "#d2baff")
QUERY = """
query($from: DateTime!, $to: DateTime!, $endCursor: String) {
  user(login: "lokialpha") {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        weeks { contributionDays { date contributionCount contributionLevel } }
      }
    }
    repositories(first: 100, after: $endCursor, privacy: PUBLIC, ownerAffiliations: [OWNER]) {
      nodes { primaryLanguage { name } }
      pageInfo { hasNextPage endCursor }
    }
  }
}
"""


def fetch(now):
    start = now.date() - timedelta(days=DAYS - 1)
    command = [
        "gh", "api", "graphql", "--paginate", "--slurp", "-f", f"query={QUERY}",
        "-f", f"from={start}T00:00:00Z", "-f", now.strftime("to=%Y-%m-%dT%H:%M:%SZ"),
    ]
    for attempt in range(3):
        try:
            return json.loads(subprocess.check_output(command, text=True, timeout=60))
        except (subprocess.SubprocessError, json.JSONDecodeError):
            if attempt == 2:
                raise
            time.sleep(5 * (attempt + 1))


def collect(pages, end):
    if not pages or any(page.get("errors") for page in pages):
        raise ValueError("Incomplete GitHub response")
    users = [page["data"]["user"] for page in pages]
    if users[-1]["repositories"]["pageInfo"]["hasNextPage"]:
        raise ValueError("Missing repository pages")
    languages = Counter(
        repo["primaryLanguage"]["name"]
        for user in users for repo in user["repositories"]["nodes"]
        if repo["primaryLanguage"]
    )
    start = end - timedelta(days=DAYS - 1)
    records = []
    for week in users[0]["contributionsCollection"]["contributionCalendar"]["weeks"]:
        for entry in week["contributionDays"]:
            day = date.fromisoformat(entry["date"])
            if start <= day <= end:
                count = entry["contributionCount"]
                if type(count) is not int or count < 0:
                    raise ValueError("Invalid daily count")
                records.append((day, count, LEVELS.index(entry["contributionLevel"])))
    records.sort()
    if len(records) != DAYS or any(
        day != start + timedelta(days=i) for i, (day, _, _) in enumerate(records)
    ):
        raise ValueError("Expected a complete 365-day contribution calendar")
    top = sorted(languages.items(), key=lambda item: (-item[1], item[0]))[:4]
    return records, top


def xy(col, row):
    return 56 + 18.5 * col, 120 + 19 * row


def snake(food):
    # Visit every active cell in date order. On an empty calendar, cross the middle.
    route = [(-1, food[0][1] if food else 3)]
    exit_cell = (53, food[-1][1] if food else 3)
    for target_x, target_y in food + [exit_cell]:
        x, y = route[-1]
        while x < target_x:
            x += 1
            route.append((x, y))
        while y != target_y:
            y += 1 if y < target_y else -1
            route.append((x, y))

    steps = len(route) - 1
    duration = max(12, steps * 0.16)
    frames = "".join(
        f"{100*i/steps:.3f}%{{transform:translate({x:g}px,{y}px)}}"
        for i, (x, y) in enumerate(xy(*point) for point in route)
    )
    css = (
        ".snake{transform:translate(-80px,-20px)}"
        "@media (prefers-reduced-motion:no-preference){"
        f".snake{{animation:walk {duration:.2f}s linear infinite}}}}"
        f"@keyframes walk{{{frames}}}"
    )
    parts = []
    colors = ("#f1ffff", "#a8fff2", "#70edde", "#51c6cc", "#4298b2", "#436e99")
    eyes = '<path d="M2 -3h1 M2 3h1" stroke="#111126" stroke-width="3" stroke-linecap="round"/>'
    for i in reversed(range(len(colors))):
        delay = duration * (i / steps - 0.18)
        parts.append(
            f'<g class="snake" style="animation-delay:{delay:.4f}s">'
            f'<rect x="-8" y="-8" width="16" height="16" rx="5" fill="{colors[i]}"/>'
            f'{eyes if i == 0 else ""}</g>'
        )
    return css, "".join(parts)


def grid(records):
    first = records[0][0]
    origin = first - timedelta(days=(first.weekday() + 1) % 7)
    cells, labels, food = [], [], []
    for day, count, level in records:
        col, row = divmod((day - origin).days, 7)
        x, y = xy(col, row)
        cells.append(f'<rect x="{x-7:g}" y="{y-7}" width="14" height="14" rx="3.3" fill="{COLORS[level]}"/>')
        if day.day == 1 and col < 51:
            labels.append(f'<text x="{x-7:g}" y="95">{month_abbr[day.month]}</text>')
        if count:
            food.append((col, row))
    css, trail = snake(food)
    body = "\n".join(cells) + f'\n<g clip-path="url(#cal)">{trail}</g>'
    return css, "".join(labels), body


def legend(languages, mobile):
    colors = ("#c8a7ff", "#f7dc87", "#fe9489", "#8bcfff")
    parts = []
    for i, (language, count) in enumerate(languages):
        if mobile:
            x, y, size, max_width = 47 + (i % 2) * 313, 323 + (i // 2) * 38, 24, 270
        else:
            x, y, size, max_width = 343 + 175 * i, 302, 19, 146
        text = f"{language}  {count}"
        fit = ""
        if len(text) * size * 0.57 > max_width:
            fit = f' textLength="{max_width}" lengthAdjust="spacingAndGlyphs"'
        parts.append(
            f'<circle cx="{x}" cy="{y-7}" r="6" fill="{colors[i]}"/>'
            f'<text x="{x+14}" y="{y}" font-size="{size}" fill="#f5f2ff"{fit}>{escape(text)}</text>'
        )
    return "".join(parts)


def render(records, languages):
    total = sum(n for _, n, _ in records)
    active = sum(n > 0 for _, n, _ in records)
    span = " – ".join(f"{d.day} {month_abbr[d.month]} {d.year}" for d in (records[0][0], records[-1][0]))
    count = f"{total:,} contribution" + ("" if total == 1 else "s")
    days = f"{active} active day" + ("" if active == 1 else "s")
    title = f"{span}. {count} on {days}. " + ", ".join(f"{lang} {n}" for lang, n in languages)
    css, labels, body = grid(records)
    common = f"""<title id="title">{escape(title)}</title>
<style>text{{font-family:"Helvetica Neue",Arial,sans-serif}}{css}</style>
<defs><clipPath id="cal"><rect x="46" y="109" width="990" height="133" rx="5"/></clipPath></defs>"""
    desktop = f"""<svg xmlns="http://www.w3.org/2000/svg" width="1080" height="336" viewBox="0 0 1080 336" role="img" aria-labelledby="title">
{common}
<rect width="1080" height="336" rx="23" fill="#141226"/>
<text x="47" y="55" font-size="30" font-weight="bold" fill="#faf6ff">{count}</text>
<text x="397" y="54" font-size="21" fill="#b8a8de">{days}</text>
<text x="1032" y="54" font-size="20" text-anchor="end" fill="#e0d6ff">{span}</text>
<g fill="#b2a9d0" font-size="18">{labels}</g>
{body}
<path d="M48 260H1032" stroke="#35324b"/>
<text x="48" y="302" font-size="19" fill="#cbc3e8">Top languages by repo count</text>
{legend(languages, False)}
</svg>
"""
    mobile = f"""<svg xmlns="http://www.w3.org/2000/svg" width="680" height="398" viewBox="0 0 680 398" role="img" aria-labelledby="title">
{common}
<rect width="680" height="398" rx="24" fill="#141226"/>
<text x="37" y="54" font-size="34" font-weight="bold" fill="#faf6ff">{count}</text>
<text x="642" y="54" text-anchor="end" font-size="25" fill="#cabdec">{days}</text>
<text x="39" y="94" font-size="24" fill="#cfcaee">{span}</text>
<g transform="translate(10 49) scale(.611)">{body}</g>
<path d="M38 222H642" stroke="#39354e"/>
<text x="38" y="269" font-size="26" fill="#cbc3e8">Top languages by repo count</text>
{legend(languages, True)}
</svg>
"""
    return {"activity.svg": desktop, "activity-mobile.svg": mobile}


def main():
    now = datetime.now(timezone.utc)
    records, languages = collect(fetch(now), now.date())
    images = render(records, languages)
    for svg in images.values():
        ElementTree.fromstring(svg)
    for name, svg in images.items():
        (ASSETS / name).write_text(svg, encoding="utf-8")
    print(f"Rendered {len(records)} days through {now.date()} UTC.")


if __name__ == "__main__":
    main()
