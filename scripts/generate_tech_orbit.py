"""Generate an animated Tech Orbit dark-terminal SVG visualization.

Uses only the Python 3 standard library. Reads local sanitized icon paths from
``scripts/tech_icons.json`` so the generated SVG has zero external runtime
dependencies, no JavaScript, and no ``foreignObject``.

All three orbital rings rotate smoothly around the central ``SD`` node using
pure CSS keyframes while each technology node counter-rotates at the exact
opposite rate so every icon and label stays upright and readable throughout
the orbit. Respects ``prefers-reduced-motion: reduce``.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Shared GitHub terminal theme palettes
THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "bg": "#0d1117",
        "bg_top": "#111722",
        "surface": "#161b22",
        "border": "#30363d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "glow_opacity": "0.20",
        "glow_mid_opacity": "0.06",
        "mono_icon": "#e6edf3",
    },
    "light": {
        "bg": "#ffffff",
        "bg_top": "#f6f8fa",
        "surface": "#f6f8fa",
        "border": "#d0d7de",
        "text": "#1f2328",
        "muted": "#59636e",
        "glow_opacity": "0.10",
        "glow_mid_opacity": "0.04",
        "mono_icon": "#1f2328",
    },
}

WIDTH = 720
HEIGHT = 560
TITLEBAR_H = 30
FOOTER_H = 38
CX = WIDTH / 2.0
CY = TITLEBAR_H + (HEIGHT - TITLEBAR_H - FOOTER_H) / 2.0

ORBITS: dict[int, dict[str, Any]] = {
    1: {
        "name": "Core Engineering",
        "r": 86.0,
        "color": "#58a6ff",
        "start_deg": -90.0,
        "duration_s": 26,
        "direction": "cw",
    },
    2: {
        "name": "Application Ecosystem",
        "r": 148.0,
        "color": "#a371f7",
        "start_deg": -67.5,
        "duration_s": 42,
        "direction": "ccw",
    },
    3: {
        "name": "Supporting Stack",
        "r": 212.0,
        "color": "#28c8df",
        "start_deg": -90.0,
        "duration_s": 60,
        "direction": "cw",
    },
}

PLANET_RADIUS = 16.0


@dataclass(frozen=True)
class TechNode:
    name: str
    category: str
    orbit: int
    logo: str
    accent: str
    angle_deg: float | None = None
    label: str | None = None


# All 21 technologies preserved from the original Toolkit.
TECHNOLOGIES: tuple[TechNode, ...] = (
    # Inner orbit — Core Engineering (4)
    TechNode("Angular", "Frontend", 1, "Angular", "#dd0031"),
    TechNode("TypeScript", "Language", 1, "TypeScript", "#3178c6"),
    TechNode("RxJS", "Reactive", 1, "RxJS", "#e11d74"),
    TechNode("Signals", "State", 1, "Signals", "#58a6ff"),
    # Middle orbit — Application Ecosystem (8)
    TechNode("React", "Frontend", 2, "React", "#61dafb"),
    TechNode("Next.js", "Fullstack", 2, "Next.js", "#e6edf3"),
    TechNode("Tailwind CSS", "Styling", 2, "Tailwind CSS", "#38bdf8", label="Tailwind"),
    TechNode("ASP.NET Core", "Backend", 2, "ASP.NET Core", "#a371f7", label="ASP.NET"),
    TechNode("C#", "Language", 2, "C#", "#9b4dca"),
    TechNode("Node.js", "Runtime", 2, "Node.js", "#39d353"),
    TechNode("PostgreSQL", "Database", 2, "PostgreSQL", "#58a6ff"),
    TechNode("SQL Server", "Database", 2, "SQL Server", "#f85149"),
    # Outer orbit — Supporting Stack (9)
    TechNode("Redis", "Cache", 3, "Redis", "#ff4438"),
    TechNode("Drizzle ORM", "ORM", 3, "Drizzle ORM", "#c5f74f", label="Drizzle"),
    TechNode("Cloudflare Workers", "Edge", 3, "Cloudflare Workers", "#f38020", label="CF Workers"),
    TechNode("Vercel", "Hosting", 3, "Vercel", "#e6edf3"),
    TechNode("Neon", "Database", 3, "Neon", "#39d353"),
    TechNode("Docker", "Containers", 3, "Docker", "#2496ed"),
    TechNode("GitHub Actions", "CI/CD", 3, "GitHub Actions", "#58a6ff", label="GH Actions"),
    TechNode("Vitest", "Testing", 3, "Vitest", "#fcc72b"),
    TechNode("Playwright", "E2E", 3, "Playwright", "#2ead33"),
)


def circle_point(r: float, angle_deg: float) -> tuple[float, float]:
    """Return SVG (x, y) on a circle centered at (CX, CY)."""
    rad = math.radians(angle_deg)
    return CX + r * math.cos(rad), CY + r * math.sin(rad)


def estimate_pill_width(label: str) -> float:
    """Estimate compact pill width for a technology label."""
    return max(60.0, 29.0 + len(label) * 6.0)


def compute_layout(
    nodes: tuple[TechNode, ...] = TECHNOLOGIES,
    angle_offsets: dict[int, float] | None = None,
) -> list[dict[str, Any]]:
    """Compute deterministic coordinates and upright bounding boxes for every node."""
    offsets = angle_offsets or {}
    by_orbit: dict[int, list[TechNode]] = {1: [], 2: [], 3: []}
    for node in nodes:
        by_orbit[node.orbit].append(node)

    placed: list[dict[str, Any]] = []
    for orbit_id, orbit_nodes in by_orbit.items():
        cfg = ORBITS[orbit_id]
        count = len(orbit_nodes)
        if count == 0:
            continue
        step = 360.0 / count
        extra = offsets.get(orbit_id, 0.0)
        for idx, node in enumerate(orbit_nodes):
            base_angle = node.angle_deg if node.angle_deg is not None else (cfg["start_deg"] + idx * step)
            angle = base_angle + extra
            x, y = circle_point(cfg["r"], angle)
            display_label = node.label or node.name
            d = PLANET_RADIUS * 2.0
            placed.append(
                {
                    "node": node,
                    "label": display_label,
                    "angle_deg": angle,
                    "x": x,
                    "y": y,
                    "r": PLANET_RADIUS,
                    "w": d,
                    "h": d,
                    "x0": x - PLANET_RADIUS,
                    "y0": y - PLANET_RADIUS,
                    "x1": x + PLANET_RADIUS,
                    "y1": y + PLANET_RADIUS,
                }
            )
    return placed


def find_collisions(layout: list[dict[str, Any]], padding: float = 2.0) -> list[tuple[str, str]]:
    """Return pairs of planet nodes whose circular discs overlap."""
    collisions: list[tuple[str, str]] = []
    for i in range(len(layout)):
        a = layout[i]
        for j in range(i + 1, len(layout)):
            b = layout[j]
            dx = a["x"] - b["x"]
            dy = a["y"] - b["y"]
            min_dist = a["r"] + b["r"] + padding
            if (dx * dx + dy * dy) < (min_dist * min_dist):
                collisions.append((a["node"].name, b["node"].name))
    return collisions


def _arc_segment(r: float, a0_deg: float, a1_deg: float) -> str:
    """Return an SVG circular arc segment path."""
    x0, y0 = circle_point(r, a0_deg)
    x1, y1 = circle_point(r, a1_deg)
    return f"M {x0:.2f} {y0:.2f} A {r:.1f} {r:.1f} 0 0 1 {x1:.2f} {y1:.2f}"


def load_icons(icon_file: Path) -> dict[str, str]:
    with open(icon_file, "r", encoding="utf-8") as handle:
        raw = json.load(handle)
    if not isinstance(raw, dict):
        raise ValueError("tech_icons.json must be a JSON object mapping logo name to SVG path data.")
    return {str(k): str(v) for k, v in raw.items()}


# Higher-contrast accent overrides for light-mode readability on #f6f8fa.
LIGHT_ACCENT_OVERRIDES: dict[str, str] = {
    "#c5f74f": "#4d7c0f",  # Drizzle ORM
    "#fcc72b": "#a16207",  # Vitest
    "#61dafb": "#0284c7",  # React
    "#38bdf8": "#0369a1",  # Tailwind CSS
    "#39d353": "#15803d",  # Node.js / Neon
}


def render_svg(
    icons: dict[str, str],
    nodes: tuple[TechNode, ...] = TECHNOLOGIES,
    username: str = "shubhamdsk",
    theme: str = "dark",
) -> str:
    """Render the complete animated Tech Orbit SVG XML."""
    t = THEMES[theme]
    bg, bg_top, surface, border, text, muted = (
        t["bg"], t["bg_top"], t["surface"], t["border"], t["text"], t["muted"]
    )
    layout = compute_layout(nodes)
    by_orbit: dict[int, list[dict[str, Any]]] = {1: [], 2: [], 3: []}
    for item in layout:
        by_orbit[item["node"].orbit].append(item)

    safe_user = html.escape(username, quote=True)
    tech_names = ", ".join(n.name for n in nodes)
    desc_text = (
        f"Animated orbital ecosystem of {len(nodes)} technologies grouped into three layers: "
        f"Core Engineering, Application Ecosystem, and Supporting Stack. "
        f"Includes {tech_names}."
    )

    css = f"""
    .orbit-ring {{ transform-origin: {CX:.1f}px {CY:.1f}px; }}
    .upright {{ transform-origin: 0px 0px; }}
    .orbit-1 {{ animation: spin-cw {ORBITS[1]["duration_s"]}s linear infinite; }}
    .counter-1 {{ animation: spin-ccw {ORBITS[1]["duration_s"]}s linear infinite; }}
    .orbit-2 {{ animation: spin-ccw {ORBITS[2]["duration_s"]}s linear infinite; }}
    .counter-2 {{ animation: spin-cw {ORBITS[2]["duration_s"]}s linear infinite; }}
    .orbit-3 {{ animation: spin-cw {ORBITS[3]["duration_s"]}s linear infinite; }}
    .counter-3 {{ animation: spin-ccw {ORBITS[3]["duration_s"]}s linear infinite; }}
    @keyframes spin-cw {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(360deg); }} }}
    @keyframes spin-ccw {{ from {{ transform: rotate(0deg); }} to {{ transform: rotate(-360deg); }} }}
    @media (prefers-reduced-motion: reduce) {{
      .orbit-1, .counter-1, .orbit-2, .counter-2, .orbit-3, .counter-3 {{ animation: none; }}
    }}
    """.strip()

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" role="img" '
        'aria-labelledby="orbit-title orbit-desc" '
        'font-family="Segoe UI, -apple-system, BlinkMacSystemFont, Helvetica Neue, Arial, sans-serif">',
        f'<title id="orbit-title">{safe_user} Tech Orbit</title>',
        f'<desc id="orbit-desc">{html.escape(desc_text, quote=True)}</desc>',
        "<defs>",
        f'<linearGradient id="bgGrad" x1="0" y1="0" x2="0" y2="1">'
        f'<stop offset="0%" stop-color="{bg_top}"/>'
        f'<stop offset="100%" stop-color="{bg}"/>'
        "</linearGradient>",
        '<radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">'
        f'<stop offset="0%" stop-color="#58a6ff" stop-opacity="{t["glow_opacity"]}"/>'
        f'<stop offset="48%" stop-color="#a371f7" stop-opacity="{t["glow_mid_opacity"]}"/>'
        f'<stop offset="100%" stop-color="{bg}" stop-opacity="0"/>'
        "</radialGradient>",
        '<linearGradient id="coreRing" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0%" stop-color="#58a6ff"/>'
        '<stop offset="50%" stop-color="#a371f7"/>'
        '<stop offset="100%" stop-color="#39d353"/>'
        "</linearGradient>",
        "</defs>",
        f"<style>{css}</style>",
        # Terminal frame
        f'<rect width="{WIDTH}" height="{HEIGHT}" rx="12" fill="url(#bgGrad)"/>',
        f'<rect x="0.5" y="0.5" width="{WIDTH - 1}" height="{HEIGHT - 1}" rx="12" '
        f'fill="none" stroke="{border}" stroke-width="1"/>',
        f'<line x1="0" y1="{TITLEBAR_H}" x2="{WIDTH}" y2="{TITLEBAR_H}" stroke="{border}" stroke-width="1"/>',
    ]

    # Ambient center glow
    parts.append(f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="220" fill="url(#coreGlow)"/>')

    # Header window dots & monospace title
    for idx, color in enumerate(("#ff5f56", "#ffbd2e", "#27c93f")):
        parts.append(f'<circle cx="{20 + idx * 16}" cy="{TITLEBAR_H / 2:.1f}" r="5" fill="{color}"/>')
    parts.append(
        f'<text x="{WIDTH / 2:.1f}" y="{TITLEBAR_H / 2 + 4:.1f}" fill="{muted}" '
        'font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace" '
        f'font-size="12" text-anchor="middle">{safe_user}@github:~$ ./tech-orbit.sh</text>'
    )

    # Static guide rings (outermost to innermost)
    accent_arcs = {
        1: [(-125, -45), (55, 135)],
        2: [(-160, -90), (15, 75)],
        3: [(-140, -60), (40, 120)],
    }
    for orbit_id in (3, 2, 1):
        cfg = ORBITS[orbit_id]
        r, col = cfg["r"], cfg["color"]
        dash = ' stroke-dasharray="4 6"' if orbit_id == 3 else ""
        parts.append(
            f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="{r:.1f}" '
            f'fill="none" stroke="{border}" stroke-width="1"{dash} opacity="0.85"/>'
        )

    # Rotating orbit groups: arcs, markers, and counter-rotating upright planet pills
    for orbit_id in (3, 2, 1):
        cfg = ORBITS[orbit_id]
        r, col = cfg["r"], cfg["color"]
        parts.append(f'<g class="orbit-ring orbit-{orbit_id}">')
        for a0, a1 in accent_arcs[orbit_id]:
            parts.append(
                f'<path d="{_arc_segment(r, a0, a1)}" fill="none" '
                f'stroke="{col}" stroke-width="1.6" stroke-linecap="round" opacity="0.6"/>'
            )
            mx, my = circle_point(r, a1)
            parts.append(f'<circle cx="{mx:.1f}" cy="{my:.1f}" r="2.6" fill="{col}" opacity="0.9"/>')

        for item in by_orbit[orbit_id]:
            node: TechNode = item["node"]
            cx_pill, cy_pill = item["x"], item["y"]
            w, h = item["w"], item["h"]
            icon_d = icons.get(node.logo)
            if not icon_d:
                raise KeyError(f"Missing embedded SVG logo path for '{node.logo}'")

            safe_name = html.escape(node.name, quote=True)
            safe_label = html.escape(item["label"], quote=True)
            safe_cat = html.escape(node.category, quote=True)
            orbit_name = html.escape(cfg["name"], quote=True)
            raw_accent = node.accent.lower()
            if raw_accent == "#e6edf3":
                accent = t["mono_icon"]
            elif theme == "light":
                accent = LIGHT_ACCENT_OVERRIDES.get(raw_accent, node.accent)
            else:
                accent = node.accent

            # Double-rotation: outer ring rotates around (CX, CY), inner group counter-rotates around (0, 0)
            parts.append(
                f'<g transform="translate({cx_pill:.2f} {cy_pill:.2f})">'
                f'<g class="upright counter-{orbit_id}">'
                f'<title>{safe_name} — {safe_cat} ({orbit_name})</title>'
                f'<circle cx="0" cy="0" r="{PLANET_RADIUS:.1f}" '
                f'fill="{surface}" stroke="{accent}" stroke-opacity="0.7" stroke-width="1.4"/>'
                f'<g transform="translate(-8.5 -8.5) scale(0.7083)">'
                f'<path d="{html.escape(icon_d, quote=True)}" fill="{accent}"/>'
                "</g>"
                f'<text x="0" y="{PLANET_RADIUS + 11.0:.1f}" fill="{text}" '
                f'font-size="9" font-weight="600" text-anchor="middle" '
                f'stroke="{bg}" stroke-width="3" paint-order="stroke">{safe_label}</text>'
                "</g></g>"
            )

        parts.append("</g>")

    # Center monogram badge (stays stationary above rings)
    parts.append(
        f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="36" fill="{surface}" '
        'stroke="url(#coreRing)" stroke-width="1.8"/>'
    )
    parts.append(
        f'<circle cx="{CX:.1f}" cy="{CY:.1f}" r="30" fill="{bg}" stroke="{border}" stroke-width="1" opacity="0.9"/>'
    )
    parts.append(
        f'<text x="{CX:.1f}" y="{CY + 1:.1f}" fill="{text}" font-size="23" font-weight="700" '
        'letter-spacing="1.5" text-anchor="middle">SD</text>'
    )
    parts.append(
        f'<text x="{CX:.1f}" y="{CY + 16:.1f}" fill="{muted}" '
        'font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace" '
        'font-size="7.2" letter-spacing="1.3" text-anchor="middle">DEVELOPER</text>'
    )

    # Footer separator and 3-layer legend
    foot_line_y = HEIGHT - FOOTER_H
    foot_y = HEIGHT - 15
    parts.append(
        f'<line x1="0" y1="{foot_line_y}" x2="{WIDTH}" y2="{foot_line_y}" stroke="{border}" stroke-width="1"/>'
    )
    legend_items = [
        (1, "Inner · Core Engineering"),
        (2, "Middle · Application Ecosystem"),
        (3, "Outer · Supporting Stack"),
    ]
    legend_xs = [120, 360, 600]
    for (orbit_id, label), lx in zip(legend_items, legend_xs):
        col = ORBITS[orbit_id]["color"]
        approx_w = len(label) * 6.1
        start_x = lx - approx_w / 2.0
        parts.append(f'<circle cx="{start_x - 8:.1f}" cy="{foot_y - 3.5:.1f}" r="3.5" fill="{col}"/>')
        parts.append(
            f'<text x="{start_x:.1f}" y="{foot_y:.1f}" fill="{muted}" '
            'font-family="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, Liberation Mono, monospace" '
            f'font-size="10.5">{html.escape(label)}</text>'
        )

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def atomic_write(path: Path, content: str) -> None:
    """Write ``content`` to ``path`` atomically."""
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


def main(argv: list[str] | None = None) -> int:
    repo_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Generate the animated Tech Orbit SVG visualization.")
    parser.add_argument(
        "--icons",
        default=str(repo_root / "scripts" / "tech_icons.json"),
        help="Path to embedded icon paths JSON.",
    )
    parser.add_argument(
        "--output",
        default=str(repo_root / "assets" / "tech-orbit.svg"),
        help="Output SVG path.",
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "shubhamdsk",
        help="GitHub username shown in the terminal header.",
    )
    parser.add_argument(
        "--theme",
        choices=("dark", "light"),
        default="dark",
        help="Color theme variant (dark or light).",
    )
    args = parser.parse_args(argv)

    layout = compute_layout(TECHNOLOGIES)
    collisions = find_collisions(layout)
    if collisions:
        print(f"WARNING: detected node overlaps: {collisions}")

    icons = load_icons(Path(args.icons))
    svg = render_svg(icons, TECHNOLOGIES, username=args.username, theme=args.theme)
    out = Path(args.output)
    atomic_write(out, svg)
    print(f"wrote {out} ({args.theme}): {len(TECHNOLOGIES)} technologies, {len(collisions)} static collisions")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
