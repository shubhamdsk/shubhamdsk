"""Generate a circular dark-terminal GitHub contribution heatmap SVG.

Uses only the Python 3 standard library. Fetches the real contribution
calendar from GitHub's GraphQL API using the ``GITHUB_TOKEN`` environment
variable (or reads a local JSON payload via ``--input-json`` for testing).

Streak convention:
    * **Current streak**: consecutive calendar days with ``count > 0`` ending
      on the latest calendar day ("today"), or on the preceding day
      ("yesterday") when the latest day has zero contributions so far.
    * **Longest streak**: longest run of consecutive calendar days with
      ``count > 0`` in the returned calendar window.
    * **Peak day**: calendar day with the highest contribution count
      (ties break deterministically toward the most recent date).

Calendar normalization:
    * Duplicate dates are merged by keeping the entry with the higher count
      (and highest level).
    * Missing dates inside the ``[min_date, max_date]`` range are filled with
      zero-contribution level-0 entries so streak, year-boundary, and leap-year
      calculations remain accurate.

Output is completely deterministic for identical input data.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import sys
import tempfile
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# GitHub dark & light terminal palettes
THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "bg": "#0d1117",
        "bg_top": "#111722",
        "frame": "#30363d",
        "title_text": "#8b949e",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "accent": "#39d353",
        "glow_opacity": "0.10",
        "palette": ["#161b22", "#0e4429", "#006d32", "#26a641", "#39d353"],
    },
    "light": {
        "bg": "#ffffff",
        "bg_top": "#f6f8fa",
        "frame": "#d0d7de",
        "title_text": "#59636e",
        "text": "#1f2328",
        "muted": "#59636e",
        "accent": "#1a7f37",
        "glow_opacity": "0.08",
        "palette": ["#ebedf0", "#9be9a8", "#40c463", "#30a14e", "#216e39"],
    },
}

PALETTE = THEMES["dark"]["palette"]

LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}

# Canvas & radial ring geometry
WIDTH = 720
HEIGHT = 590
TITLEBAR_H = 30
CX = WIDTH / 2.0
CY = (HEIGHT + TITLEBAR_H) / 2.0 - 14.0
R_INNER = 112.0
RING_STEP = 17.5
RING_GAP = 3.0
SPOKE_GAP_DEG = 0.75
TOTAL_WEEKS = 53

GRAPHQL_ENDPOINT = "https://api.github.com/graphql"
GRAPHQL_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
            color
          }
        }
      }
    }
  }
}
""".strip()


def fetch_calendar_graphql(username: str, token: str, as_of: date | None = None) -> dict[str, Any]:
    """Fetch the most recent 365 days of contribution calendar data."""
    end_day = as_of or datetime.now(timezone.utc).date()
    start_day = end_day - timedelta(days=364)

    payload = json.dumps(
        {
            "query": GRAPHQL_QUERY,
            "variables": {
                "login": username,
                "from": f"{start_day.isoformat()}T00:00:00Z",
                "to": f"{end_day.isoformat()}T23:59:59Z",
            },
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        GRAPHQL_ENDPOINT,
        data=payload,
        method="POST",
        headers={
            "Authorization": f"bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "shubhamdsk-circular-contributions",
        },
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {body}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"GitHub GraphQL network error: {exc.reason}") from exc

    data = json.loads(raw)
    if data.get("errors"):
        messages = "; ".join(str(e.get("message", e)) for e in data["errors"])
        raise RuntimeError(f"GitHub GraphQL errors: {messages}")

    user = (data.get("data") or {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{username}' not found in GraphQL response.")

    return user["contributionsCollection"]["contributionCalendar"]


def _parse_level(value: Any, count: int) -> int:
    """Normalize a GraphQL or integer contribution level to 0..4."""
    if isinstance(value, str):
        mapped = LEVEL_MAP.get(value.upper())
        if mapped is not None:
            return mapped
    if isinstance(value, int) and 0 <= value <= 4:
        return value
    if count <= 0:
        return 0
    if count <= 3:
        return 1
    if count <= 6:
        return 2
    if count <= 9:
        return 3
    return 4


def normalize_calendar(calendar: dict[str, Any]) -> tuple[list[dict[str, Any]], int]:
    """Normalize, deduplicate, and fill missing dates from a contribution calendar.

    Returns ``(sorted_days, total_contributions)``.
    """
    by_date: dict[str, dict[str, Any]] = {}
    for week in calendar.get("weeks", []):
        for entry in week.get("contributionDays", []):
            raw_date = entry.get("date")
            if not raw_date:
                continue
            # Validate ISO date format
            parsed_date = date.fromisoformat(raw_date)
            iso = parsed_date.isoformat()
            count = int(entry.get("contributionCount", entry.get("count", 0)) or 0)
            if count < 0:
                count = 0
            level = _parse_level(entry.get("contributionLevel", entry.get("level")), count)

            existing = by_date.get(iso)
            if existing is None or (count, level) > (existing["count"], existing["level"]):
                by_date[iso] = {"date": iso, "count": count, "level": level}

    if not by_date:
        return [], int(calendar.get("totalContributions", 0) or 0)

    first_day = date.fromisoformat(min(by_date))
    last_day = date.fromisoformat(max(by_date))

    filled: list[dict[str, Any]] = []
    cursor = first_day
    while cursor <= last_day:
        iso = cursor.isoformat()
        filled.append(by_date.get(iso, {"date": iso, "count": 0, "level": 0}))
        cursor += timedelta(days=1)

    total_raw = calendar.get("totalContributions")
    if total_raw is None:
        total = sum(d["count"] for d in filled)
    else:
        total = max(0, int(total_raw))

    return filled, total


def compute_stats(days: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    """Compute summary stats from normalized, gap-free daily records."""
    if total is None:
        total = sum(d["count"] for d in days)

    if not days:
        return {
            "total": int(total),
            "current_streak": 0,
            "longest_streak": 0,
            "peak_date": "N/A",
            "peak_count": 0,
        }

    # Longest streak across the full window
    longest_streak = 0
    running = 0
    for d in days:
        if d["count"] > 0:
            running += 1
            if running > longest_streak:
                longest_streak = running
        else:
            running = 0

    # Current streak: consecutive active days ending today or yesterday
    current_streak = 0
    idx = len(days) - 1
    if days[idx]["count"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["count"] > 0:
        current_streak += 1
        idx -= 1

    # Peak day (ties break toward the most recent date)
    peak_day = max(days, key=lambda d: (d["count"], d["date"]))

    return {
        "total": int(total),
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "peak_date": peak_day["date"],
        "peak_count": peak_day["count"],
    }


def group_into_weeks(days: list[dict[str, Any]]) -> list[list[dict[str, Any] | None]]:
    """Group daily records into Sunday-start weeks (index 0=Sun .. 6=Sat)."""
    if not days:
        return []

    weeks: list[list[dict[str, Any] | None]] = []
    current_week: list[dict[str, Any] | None] = [None] * 7
    for d in days:
        dt = date.fromisoformat(d["date"])
        # Convert Python weekday (Mon=0..Sun=6) to Sun=0..Sat=6
        sun_idx = (dt.weekday() + 1) % 7
        if sun_idx == 0 and any(current_week):
            weeks.append(current_week)
            current_week = [None] * 7
        current_week[sun_idx] = d

    if any(current_week):
        weeks.append(current_week)

    # Keep at most the most recent TOTAL_WEEKS columns
    if len(weeks) > TOTAL_WEEKS:
        weeks = weeks[-TOTAL_WEEKS:]

    return weeks


def _polar(r: float, angle_deg: float) -> tuple[float, float]:
    """Convert polar coordinates to SVG (x, y) with 0 deg at 12 o'clock, clockwise."""
    rad = math.radians(angle_deg - 90.0)
    return CX + r * math.cos(rad), CY + r * math.sin(rad)


def _annular_sector_path(r_in: float, r_out: float, a0: float, a1: float) -> str:
    """Return an SVG path string for an annular sector cell."""
    x0, y0 = _polar(r_out, a0)
    x1, y1 = _polar(r_out, a1)
    x2, y2 = _polar(r_in, a1)
    x3, y3 = _polar(r_in, a0)
    return (
        f"M {x0:.2f} {y0:.2f} "
        f"A {r_out:.2f} {r_out:.2f} 0 0 1 {x1:.2f} {y1:.2f} "
        f"L {x2:.2f} {y2:.2f} "
        f"A {r_in:.2f} {r_in:.2f} 0 0 0 {x3:.2f} {y3:.2f} Z"
    )


def render_svg(
    username: str,
    days: list[dict[str, Any]],
    total: int | None = None,
    *,
    is_sample: bool = False,
    theme: str = "dark",
) -> str:
    """Render the complete circular contribution heatmap SVG XML."""
    t = THEMES[theme]
    bg, bg_top, frame, title_color, text, muted, accent, palette = (
        t["bg"], t["bg_top"], t["frame"], t["title_text"], t["text"], t["muted"], t["accent"], t["palette"]
    )
    stats = compute_stats(days, total=total)
    weeks = group_into_weeks(days)
    num_weeks = max(TOTAL_WEEKS, len(weeks))
    deg_per_week = 360.0 / num_weeks
    r_outer_edge = R_INNER + 7 * RING_STEP

    safe_user = html.escape(username, quote=True)
    header_text = f"{safe_user}@github:~$ ./contributions.sh"
    if is_sample:
        title_text = f"{safe_user} circular GitHub contribution graph (sample preview)"
    else:
        title_text = f"{safe_user} circular GitHub contribution graph"

    desc_text = (
        f"{stats['total']:,} contributions in the last year. "
        f"Current streak: {stats['current_streak']} days. "
        f"Longest streak: {stats['longest_streak']} days. "
        f"Peak day: {stats['peak_date']} with {stats['peak_count']} commits."
    )

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        'aria-labelledby="contrib-title contrib-desc" '
        'font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace">',
        f'<title id="contrib-title">{title_text}</title>',
        f'<desc id="contrib-desc">{html.escape(desc_text, quote=True)}</desc>',
        "<defs>",
        f'<linearGradient id="bgGrad" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{bg_top}"/>'
        f'<stop offset="100%" stop-color="{bg}"/>'
        "</linearGradient>",
        '<radialGradient id="centerGlow" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0%" stop-color="{accent}" stop-opacity="{t["glow_opacity"]}"/>'
        f'<stop offset="70%" stop-color="{accent}" stop-opacity="0.02"/>'
        f'<stop offset="100%" stop-color="{accent}" stop-opacity="0"/>'
        "</radialGradient>",
        "</defs>",
        # Terminal frame
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="12" fill="url(#bgGrad)"/>',
        f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{HEIGHT - 1}" rx="12" '
        f'fill="none" stroke="{frame}" stroke-width="1"/>',
        f'<line x1="0" y1="{TITLEBAR_H}" x2="{WIDTH}" y2="{TITLEBAR_H}" stroke="{frame}" stroke-width="1"/>',
    ]

    # macOS-style window control dots
    for idx, color in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        parts.append(f'<circle cx="{20 + idx * 16}" cy="{TITLEBAR_H / 2:.1f}" r="5" fill="{color}"/>')

    parts.append(
        f'<text x="{WIDTH / 2:.1f}" y="{TITLEBAR_H / 2 + 4:.1f}" fill="{title_color}" '
        f'font-size="12" text-anchor="middle">{header_text}</text>'
    )

    # Ambient glow and inner/outer guide circles
    parts.append(f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="{R_INNER - 4:.1f}" fill="url(#centerGlow)"/>')
    parts.append(
        f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="{R_INNER - 8:.1f}" '
        f'fill="none" stroke="{frame}" stroke-width="1" opacity="0.65"/>'
    )
    parts.append(
        f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="{r_outer_edge + 10:.1f}" '
        f'fill="none" stroke="{frame}" stroke-width="1" stroke-dasharray="3 5" opacity="0.65"/>'
    )

    # Month labels and tick marks around circumference
    seen_months: set[str] = set()
    placed_angles: list[float] = []
    for wi, week in enumerate(weeks):
        first_day = next((d for d in week if d is not None), None)
        if first_day is None:
            continue
        ym = first_day["date"][:7]
        if ym in seen_months:
            continue
        seen_months.add(ym)
        angle = wi * deg_per_week + deg_per_week / 2.0
        # Avoid overlapping month labels near the 12 o'clock seam
        if any(min(abs(angle - pa), 360.0 - abs(angle - pa)) < 22.0 for pa in placed_angles):
            continue
        placed_angles.append(angle)
        mon_label = html.escape(datetime.strptime(ym, "%Y-%m").strftime("%b"))
        tx0, ty0 = _polar(r_outer_edge + 6.0, angle)
        tx1, ty1 = _polar(r_outer_edge + 12.0, angle)
        lx, ly = _polar(r_outer_edge + 26.0, angle)
        parts.append(
            f'<line x1="{tx0:.1f}" y1="{ty0:.1f}" x2="{tx1:.1f}" y2="{ty1:.1f}" '
            f'stroke="{muted}" stroke-width="1" opacity="0.55"/>'
        )
        parts.append(
            f'<text x="{lx:.1f}" y="{ly + 4.0:.1f}" fill="{muted}" font-size="10.5" '
            f'text-anchor="middle">{mon_label}</text>'
        )

    # 53 angular week columns x 7 concentric weekday rings (Sun=inner .. Sat=outer)
    for wi, week in enumerate(weeks):
        a0 = wi * deg_per_week + SPOKE_GAP_DEG / 2.0
        a1 = (wi + 1) * deg_per_week - SPOKE_GAP_DEG / 2.0
        for di, day in enumerate(week):
            if day is None:
                continue
            r_in = R_INNER + di * RING_STEP
            r_out = r_in + RING_STEP - RING_GAP
            level = max(0, min(4, int(day["level"])))
            color = palette[level]
            path_d = _annular_sector_path(r_in, r_out, a0, a1)
            count = day["count"]
            label = "contribution" if count == 1 else "contributions"
            tip = html.escape(f"{day['date']}: {count} {label}")
            parts.append(f'<path d="{path_d}" fill="{color}"><title>{tip}</title></path>')

    # Center summary readout
    parts.append(
        f'<text x="{CX:.1f}" y="{CY - 12:.1f}" fill="{text}" font-size="34" '
        f'font-weight="700" text-anchor="middle">{stats["total"]:,}</text>'
    )
    parts.append(
        f'<text x="{CX:.1f}" y="{CY + 10:.1f}" fill="{muted}" font-size="11.5" '
        f'text-anchor="middle">contributions &#183; last year</text>'
    )
    parts.append(
        f'<text x="{CX:.1f}" y="{CY + 30:.1f}" fill="{accent}" font-size="11" '
        f'text-anchor="middle">streak {stats["current_streak"]}d &#183; best {stats["longest_streak"]}d</text>'
    )

    # Footer: peak day, ring ordering, color legend
    foot_y = HEIGHT - 20
    safe_peak_date = html.escape(stats["peak_date"])
    commit_word = "commit" if stats["peak_count"] == 1 else "commits"
    parts.append(
        f'<text x="24" y="{foot_y}" fill="{muted}" font-size="11">'
        f'peak: <tspan fill="{text}">{safe_peak_date}</tspan> ({stats["peak_count"]} {commit_word})</text>'
    )
    parts.append(
        f'<text x="{CX:.1f}" y="{foot_y}" fill="{muted}" font-size="10.5" '
        f'text-anchor="middle">rings: Sun &#8594; Sat</text>'
    )

    legend_x = WIDTH - 150
    parts.append(
        f'<text x="{legend_x - 8}" y="{foot_y}" fill="{muted}" font-size="10.5" text-anchor="end">Less</text>'
    )
    for i, col in enumerate(palette):
        parts.append(
            f'<rect x="{legend_x + i * 16}" y="{foot_y - 10}" width="12" height="12" rx="2.5" fill="{col}"/>'
        )
    parts.append(
        f'<text x="{legend_x + len(palette) * 16 + 4}" y="{foot_y}" fill="{muted}" font-size="10.5">More</text>'
    )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def atomic_write(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` atomically so partial writes cannot corrupt it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp_", suffix=path.suffix)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def build_sample_calendar(end_day: date | None = None) -> dict[str, Any]:
    """Build a deterministic empty placeholder calendar when no API token is available."""
    today = end_day or datetime.now(timezone.utc).date()
    start = today - timedelta(days=364)
    days = []
    cursor = start
    while cursor <= today:
        days.append(
            {
                "date": cursor.isoformat(),
                "contributionCount": 0,
                "contributionLevel": "NONE",
                "color": PALETTE[0],
            }
        )
        cursor += timedelta(days=1)
    return {
        "totalContributions": 0,
        "weeks": [{"contributionDays": days}],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate circular GitHub contribution heatmap SVG.")
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "shubhamdsk",
        help="GitHub username (defaults to GITHUB_USERNAME, GITHUB_REPOSITORY_OWNER, or shubhamdsk).",
    )
    parser.add_argument(
        "--output",
        default=str(Path(__file__).resolve().parent.parent / "assets" / "circular-contributions.svg"),
        help="Output SVG file path.",
    )
    parser.add_argument(
        "--input-json",
        help="Read contribution calendar JSON from a local file instead of calling GitHub GraphQL.",
    )
    parser.add_argument(
        "--sample",
        action="store_true",
        help="Generate an empty placeholder calendar (0 contributions) when no API token is set.",
    )
    parser.add_argument(
        "--theme",
        choices=("dark", "light"),
        default="dark",
        help="Color theme variant (dark or light).",
    )
    args = parser.parse_args(argv)

    is_sample = False
    if args.input_json:
        with open(args.input_json, "r", encoding="utf-8") as handle:
            raw_json = json.load(handle)
        calendar = raw_json.get("contributionCalendar", raw_json)
    elif args.sample:
        calendar = build_sample_calendar()
        is_sample = True
    else:
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if not token:
            print("ERROR: GITHUB_TOKEN environment variable is required for GraphQL API access.", file=sys.stderr)
            return 1
        try:
            calendar = fetch_calendar_graphql(args.username, token)
        except Exception as exc:
            print(f"ERROR: Failed to fetch contributions for '{args.username}': {exc}", file=sys.stderr)
            return 1

    days, total = normalize_calendar(calendar)
    svg = render_svg(args.username, days, total=total, is_sample=is_sample, theme=args.theme)
    output_path = Path(args.output)
    atomic_write(output_path, svg)
    stats = compute_stats(days, total=total)
    print(
        f"wrote {output_path} ({args.theme}): {len(days)} days, {stats['total']} contributions, "
        f"streak {stats['current_streak']}d, best {stats['longest_streak']}d, "
        f"peak {stats['peak_date']} ({stats['peak_count']})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
