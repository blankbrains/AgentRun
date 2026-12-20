"""Small hand-rolled SVG kit used by ``render_diagrams.py``.

Everything is plain string concatenation on purpose: the diagrams are part of
the docs, so they must stay editable in a normal code review without pulling in
a rendering dependency. The kit provides the shared visual language (pastel
cards, numbered sections, vector icons, rounded connectors, soft shadows) so
all diagrams in ``docs/assets`` look like one family.
"""

from __future__ import annotations

import math
from typing import Iterable, Sequence

FONT = "'Inter','Segoe UI','PingFang SC','Noto Sans SC','Microsoft YaHei',sans-serif"
MONO = "'JetBrains Mono','SFMono-Regular','Consolas','Courier New',monospace"

PALETTE: dict[str, dict[str, str]] = {
    "blue": {"main": "#2563EB", "dark": "#1D4ED8", "soft": "#EFF6FF", "border": "#BFDBFE", "tint": "#DBEAFE"},
    "indigo": {"main": "#4F46E5", "dark": "#4338CA", "soft": "#EEF2FF", "border": "#C7D2FE", "tint": "#E0E7FF"},
    "violet": {"main": "#7C3AED", "dark": "#6D28D9", "soft": "#F5F3FF", "border": "#DDD6FE", "tint": "#EDE9FE"},
    "teal": {"main": "#0D9488", "dark": "#0F766E", "soft": "#F0FDFA", "border": "#99F6E4", "tint": "#CCFBF1"},
    "emerald": {"main": "#059669", "dark": "#047857", "soft": "#ECFDF5", "border": "#A7F3D0", "tint": "#D1FAE5"},
    "amber": {"main": "#D97706", "dark": "#B45309", "soft": "#FFFBEB", "border": "#FDE68A", "tint": "#FEF3C7"},
    "orange": {"main": "#EA580C", "dark": "#C2410C", "soft": "#FFF7ED", "border": "#FED7AA", "tint": "#FFEDD5"},
    "rose": {"main": "#E11D48", "dark": "#BE123C", "soft": "#FFF1F2", "border": "#FECDD3", "tint": "#FFE4E6"},
    "sky": {"main": "#0284C7", "dark": "#0369A1", "soft": "#F0F9FF", "border": "#BAE6FD", "tint": "#E0F2FE"},
    "slate": {"main": "#475569", "dark": "#334155", "soft": "#F8FAFC", "border": "#CBD5E1", "tint": "#E2E8F0"},
    "fuchsia": {"main": "#C026D3", "dark": "#A21CAF", "soft": "#FDF4FF", "border": "#F5D0FE", "tint": "#FAE8FF"},
    "lime": {"main": "#65A30D", "dark": "#4D7C0F", "soft": "#F7FEE7", "border": "#D9F99D", "tint": "#ECFCCB"},
}

# 24x24 stroke icons (inherits stroke/fill from the wrapping <g>).
ICONS: dict[str, str] = {
    "shield": '<path d="M12 3 19.5 6v5.5c0 4.7-3.2 8.1-7.5 9.5-4.3-1.4-7.5-4.8-7.5-9.5V6z"/>',
    "shield_check": '<path d="M12 3 19.5 6v5.5c0 4.7-3.2 8.1-7.5 9.5-4.3-1.4-7.5-4.8-7.5-9.5V6z"/><path d="M8.6 12.1l2.4 2.4 4.6-4.9"/>',
    "lock": '<rect x="5" y="11" width="14" height="9.5" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "db": '<ellipse cx="12" cy="6" rx="7.5" ry="3"/><path d="M4.5 6v6c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3V6"/><path d="M4.5 12v6c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-6"/>',
    "chip": '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M10 3.5V7M14 3.5V7M10 17v3.5M14 17v3.5M3.5 10H7M3.5 14H7M17 10h3.5M17 14h3.5"/>',
    "gear": '<circle cx="12" cy="12" r="3.2"/><path d="M12 3.5v2.6M12 17.9v2.6M3.5 12h2.6M17.9 12h2.6M6 6l1.9 1.9M16.1 16.1L18 18M18 6l-1.9 1.9M7.9 16.1L6 18"/>',
    "check": '<path d="M5 12.5l4.8 4.8L19 7.5"/>',
    "bolt": '<path d="M13.2 2.5 5 13.5h5.6l-1 8L18.8 10.5h-5.7z"/>',
    "eye": '<path d="M2.5 12c2.5-4.5 6-6.5 9.5-6.5S19 7.5 21.5 12c-2.5 4.5-6 6.5-9.5 6.5S5 16.5 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
    "branch": '<circle cx="6.5" cy="6" r="2.2"/><circle cx="6.5" cy="18" r="2.2"/><circle cx="17.5" cy="9" r="2.2"/><path d="M6.5 8.2v7.6M17.5 11.2c0 3.4-3 4.6-8.5 5.2"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.2V12l3.2 2"/>',
    "terminal": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><path d="M7.5 9.8l3 2.2-3 2.2M13 14.2h4"/>',
    "search": '<circle cx="11" cy="11" r="6.2"/><path d="M15.6 15.6L20.5 20.5"/>',
    "file": '<path d="M6.5 3.5h7l4.5 4.5v12.5h-11.5z"/><path d="M13.5 3.5V8H18"/>',
    "layers": '<path d="M12 3.5 21 8l-9 4.5L3 8z"/><path d="M5 11.6 12 15l7-3.4M5 15.2 12 18.6l7-3.4"/>',
    "link": '<path d="M10 14l4-4"/><path d="M8.4 10.6 5.8 13.2a3.4 3.4 0 0 0 4.8 4.8l2.6-2.6"/><path d="M15.6 13.4l2.6-2.6a3.4 3.4 0 0 0-4.8-4.8l-2.6 2.6"/>',
    "play": '<path d="M8 5.2 18.5 12 8 18.8z"/>',
    "route": '<path d="M3.5 6.5H10a3 3 0 0 1 3 3v5a3 3 0 0 0 3 3h4.5"/><path d="M17.2 15l3 2.5-3 2.5"/>',
    "key": '<circle cx="8" cy="15.5" r="3.8"/><path d="M10.8 12.7 19 4.5M15.2 8.3l2.6 2.6M17.6 5.9l2.2 2.2"/>',
    "gauge": '<path d="M4 16.5a8.5 8.5 0 1 1 16 0"/><path d="M12 16.5l4-5.5"/><circle cx="12" cy="16.8" r="1.1"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.4-5.7"/><path d="M20 4v4.2h-4.2"/>',
    "user": '<circle cx="12" cy="8.2" r="3.6"/><path d="M4.8 20.2c.9-3.8 3.7-5.8 7.2-5.8s6.3 2 7.2 5.8"/>',
    "spark": '<path d="M11 3.5l1.8 4.8 4.8 1.8-4.8 1.8L11 16.7l-1.8-4.8L4.4 10.1l4.8-1.8z"/><path d="M18.2 15.2l.6 1.7 1.7.6-1.7.6-.6 1.7-.6-1.7-1.7-.6 1.7-.6z"/>',
    "doc": '<path d="M6.5 3.5h7l4.5 4.5v12.5h-11.5z"/><path d="M9.5 12h5M9.5 15.5h5"/>',
    "flag": '<path d="M6 21V4M6 4.8h11l-2.2 3.6L17 12H6"/>',
    "target": '<circle cx="12" cy="12" r="8.5"/><circle cx="12" cy="12" r="4.6"/><circle cx="12" cy="12" r="1"/>',
    "cloud": '<path d="M7 18.5h10a3.5 3.5 0 0 0 .4-7 5.2 5.2 0 0 0-9.9-1.3A4.2 4.2 0 0 0 7 18.5z"/>',
    "box": '<path d="M12 3 20 7v10l-8 4-8-4V7z"/><path d="M4 7l8 4 8-4M12 11v10"/>',
    "warn": '<path d="M12 4 21 19.5H3z"/><path d="M12 9.5v4.5"/><circle cx="12" cy="16.8" r="0.9"/>',
    "pause": '<rect x="6.5" y="4.5" width="4" height="15" rx="1.4"/><rect x="13.5" y="4.5" width="4" height="15" rx="1.4"/>',
    "stop": '<circle cx="12" cy="12" r="8.5"/><rect x="9" y="9" width="6" height="6" rx="1"/>',
    "book": '<path d="M4 5.5c3-.8 5.5-.8 8 .8 2.5-1.6 5-1.6 8-.8v13c-3-.8-5.5-.8-8 .8-2.5-1.6-5-1.6-8-.8z"/><path d="M12 6.3v13"/>',
    "plug": '<path d="M9 3v5M15 3v5"/><path d="M6.5 8h11v3.2a5.5 5.5 0 0 1-11 0z"/><path d="M12 16.7V21"/>',
    "scissors": '<circle cx="6" cy="6.5" r="2.5"/><circle cx="6" cy="17.5" r="2.5"/><path d="M8 8.2 20 17M8 15.8 20 7"/>',
    "shield_x": '<path d="M12 3 19.5 6v5.5c0 4.7-3.2 8.1-7.5 9.5-4.3-1.4-7.5-4.8-7.5-9.5V6z"/><path d="M9.4 9.4l5.2 5.2M14.6 9.4l-5.2 5.2"/>',
}


def esc(text: str) -> str:
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def est_width(text: str, size: float) -> float:
    """Rough rendered width (px) used for overflow linting only."""
    w = 0.0
    for ch in text:
        o = ord(ch)
        if o > 0x2E80:
            w += size * 1.0
        elif ch in "ilj.,:;'|!":
            w += size * 0.32
        elif ch in "mwMW@":
            w += size * 0.86
        elif ch.isupper():
            w += size * 0.68
        elif ch == " ":
            w += size * 0.30
        else:
            w += size * 0.56
    return w


def rounded_path(points: Sequence[tuple[float, float]], r: float = 10.0) -> str:
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        return ""
    if len(pts) == 2:
        return f"M {pts[0][0]:.1f} {pts[0][1]:.1f} L {pts[1][0]:.1f} {pts[1][1]:.1f}"
    d = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for i in range(1, len(pts) - 1):
        p0, p, p1 = pts[i - 1], pts[i], pts[i + 1]
        v1 = (p[0] - p0[0], p[1] - p0[1])
        v2 = (p1[0] - p[0], p1[1] - p[1])
        l1 = math.hypot(*v1) or 1.0
        l2 = math.hypot(*v2) or 1.0
        r1 = min(r, l1 / 2)
        r2 = min(r, l2 / 2)
        a = (p[0] - v1[0] / l1 * r1, p[1] - v1[1] / l1 * r1)
        b = (p[0] + v2[0] / l2 * r2, p[1] + v2[1] / l2 * r2)
        d.append(f"L {a[0]:.1f} {a[1]:.1f} Q {p[0]:.1f} {p[1]:.1f} {b[0]:.1f} {b[1]:.1f}")
    d.append(f"L {pts[-1][0]:.1f} {pts[-1][1]:.1f}")
    return " ".join(d)


class Canvas:
    def __init__(self, width: int, height: int, *, bg: str = "mesh"):
        self.w = width
        self.h = height
        self.bg = bg
        self.parts: list[str] = []
        self.warnings: list[str] = []
        self._clip = 0

    # ---------- primitives ----------
    def raw(self, s: str) -> None:
        self.parts.append(s)

    def rect(self, x, y, w, h, fill="#FFFFFF", stroke="none", rx=14, sw=1.2, dash=None, shadow=None, opacity=None):
        extra = ""
        if dash:
            extra += f' stroke-dasharray="{dash}"'
        if shadow:
            extra += f' filter="url(#{shadow})"'
        if opacity is not None:
            extra += f' opacity="{opacity}"'
        self.parts.append(
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="{rx}" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="{sw}"{extra}/>'
        )

    def text(self, x, y, content, size=13, weight=500, fill="#0F172A", anchor="start", spacing=None, opacity=None, mono=False, maxw=None):
        if maxw is not None:
            width = est_width(content, size)
            if width > maxw + 0.5:
                self.warnings.append(f"text overflow ({width:.0f}>{maxw:.0f}px): {content[:48]}")
        ls = f' letter-spacing="{spacing}"' if spacing else ""
        op = f' opacity="{opacity}"' if opacity else ""
        fam = MONO if mono else FONT
        self.parts.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}" font-family="{fam}"{ls}{op}>{esc(content)}</text>'
        )

    def icon(self, cx, cy, name, color, size=16, sw=1.7, opacity=None):
        inner = ICONS.get(name)
        if inner is None:
            self.warnings.append(f"unknown icon '{name}'")
            return
        s = size / 24.0
        tx = cx - size / 2
        ty = cy - size / 2
        op = f' opacity="{opacity}"' if opacity else ""
        self.parts.append(
            f'<g transform="translate({tx:.1f},{ty:.1f}) scale({s:.4f})" fill="none" stroke="{color}" '
            f'stroke-width="{sw / s:.2f}" stroke-linecap="round" stroke-linejoin="round"{op}>{inner}</g>'
        )

    # ---------- composites ----------
    def header(self, title, subtitle, *, accent="indigo", legend=None, tag=None):
        c = PALETTE[accent]
        # accent bar with gradient
        self.raw(
            f'<rect x="44" y="36" width="6" height="38" rx="3" fill="url(#bar-{accent})"/>'
        )
        self.text(62, 60, title, size=29, weight=800, fill="url(#ink)")
        self.text(62, 88, subtitle, size=14.2, weight=450, fill="#64748B", maxw=self.w - 120)
        if tag:
            self.pill(self.w - 44 - est_width(tag, 11.6) - 34, 34, est_width(tag, 11.6) + 34, 26, tag, accent, filled=False, size=11.6, weight=650)
        if legend:
            lx = 44
            ly = 116
            for label, color in legend:
                cc = PALETTE[color]
                self.raw(f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{cc["main"]}"/>')
                self.text(lx + 16, ly, label, size=11.8, weight=550, fill="#475569")
                lx += est_width(label, 11.8) + 40

    def section(self, x, y, w, h, num, title, color, *, sub=None, note=None):
        c = PALETTE[color]
        self.rect(x, y, w, h, f"url(#soft-{color})", c["border"], rx=20, sw=1.4, shadow="shadow")
        # header badge
        self.raw(f'<rect x="{x + 20}" y="{y + 16}" width="30" height="24" rx="8" fill="{c["main"]}"/>')
        self.text(x + 35, y + 32.5, num, size=11.5, weight=750, fill="#FFFFFF", anchor="middle")
        self.text(x + 60, y + 33, title, size=14.8, weight=750, fill=c["dark"], maxw=w - 80)
        if note:
            self.text(x + w - 20, y + 32.5, note, size=10.8, weight=550, fill=c["main"], anchor="end")
        if sub:
            self.text(x + 60, y + 49, sub, size=10.4, weight=450, fill="#64748B", maxw=w - 80)

    def chip(
        self,
        x,
        y,
        w,
        h,
        title,
        lines: Iterable[str] = (),
        color="blue",
        *,
        icon=None,
        center=False,
        label_size=13.2,
        line_size=10.8,
        fill="#FFFFFF",
        bar=True,
        badge=None,
        badge_color=None,
        title_color=None,
        sub_color="#64748B",
        border=None,
        shadow=None,
        rx=11,
        align_center=False,
    ):
        c = PALETTE[color]
        lines = [ln for ln in lines if ln]
        self.rect(x, y, w, h, fill, border or c["border"], rx=rx, sw=1.1, shadow=shadow)
        if bar and not center:
            self.raw(f'<rect x="{x}" y="{y + 6}" width="4" height="{h - 12}" rx="2" fill="{c["main"]}"/>')
        if center:
            # centered big card (title + sub lines)
            block = label_size + 4 + len(lines) * (line_size + 4)
            top = y + (h - block) / 2 + label_size * 0.85
            self.text(x + w / 2, top, title, size=label_size, weight=700, fill=title_color or "#0F172A", anchor="middle", maxw=w - 24)
            for i, ln in enumerate(lines):
                self.text(
                    x + w / 2,
                    top + 5 + (i + 1) * (line_size + 4) + line_size * 0.55,
                    ln,
                    size=line_size,
                    weight=450,
                    fill=sub_color,
                    anchor="middle",
                    maxw=w - 24,
                )
            return
        left = x + 16
        if icon:
            cc = PALETTE[badge_color or color]
            cx = x + 16 + 15
            cy = y + h / 2
            self.raw(f'<circle cx="{cx}" cy="{cy}" r="15" fill="{cc["soft"]}" stroke="{cc["border"]}" stroke-width="1"/>')
            self.icon(cx, cy, icon, cc["main"], size=15)
            left = x + 16 + 30 + 9
        right_pad = 12 + (30 if badge else 0)
        avail = x + w - right_pad - left
        if lines:
            lh = line_size + 4.2
            block = label_size + 3 + len(lines) * lh
            top = y + (h - block) / 2
            self.text(left, top + label_size * 0.92, title, size=label_size, weight=680, fill=title_color or "#0F172A", maxw=avail)
            for i, ln in enumerate(lines):
                self.text(
                    left,
                    top + label_size + 3 + i * lh + line_size * 0.92,
                    ln,
                    size=line_size,
                    weight=450,
                    fill=sub_color,
                    maxw=avail,
                )
        else:
            self.text(left, y + h / 2 + label_size * 0.36, title, size=label_size, weight=680, fill=title_color or "#0F172A", maxw=avail)
        if badge:
            bc = PALETTE[badge_color or color]
            bw = est_width(badge, 10) + 18
            self.raw(
                f'<rect x="{x + w - bw - 10:.1f}" y="{y + h / 2 - 11:.1f}" width="{bw:.1f}" height="22" rx="11" '
                f'fill="{bc["soft"]}" stroke="{bc["border"]}" stroke-width="1"/>'
            )
            self.text(x + w - bw / 2 - 10, y + h / 2 + 3.8, badge, size=10, weight=650, fill=bc["dark"], anchor="middle")

    def pill(self, x, y, w, h, label, color="indigo", *, filled=False, size=11.4, weight=650, icon=None):
        c = PALETTE[color]
        if filled:
            self.rect(x, y, w, h, c["main"], "none", rx=h / 2, sw=0)
            self.text(x + w / 2, y + h / 2 + size * 0.36, label, size=size, weight=weight, fill="#FFFFFF", anchor="middle", maxw=w - 10)
        else:
            self.rect(x, y, w, h, c["soft"], c["border"], rx=h / 2, sw=1)
            self.text(x + w / 2, y + h / 2 + size * 0.36, label, size=size, weight=weight, fill=c["dark"], anchor="middle", maxw=w - 10)

    def note(self, x, y, w, h, text, color="slate", *, icon="spark", size=11.0, weight=500, fill=None, rx=10):
        c = PALETTE[color]
        self.rect(x, y, w, h, fill or c["soft"], c["border"], rx=rx, sw=1)
        if icon:
            self.icon(x + 20, y + h / 2, icon, c["main"], size=14)
            self.text(x + 36, y + h / 2 + size * 0.36, text, size=size, weight=weight, fill=c["dark"], maxw=w - 48)
        else:
            self.text(x + 14, y + h / 2 + size * 0.36, text, size=size, weight=weight, fill=c["dark"], maxw=w - 28)

    def arrow(
        self,
        points,
        color="slate",
        *,
        dash=None,
        both=False,
        sw=2.0,
        width=None,
        curve=None,
        opacity=None,
        marker=True,
    ):
        c = PALETTE[color]
        col = width or c["main"]
        if curve == "h":
            (x1, y), (x2, _) = points[0], points[-1]
            mx = (x1 + x2) / 2
            d = f"M {x1} {y} C {mx} {y} {mx} {y} {x2} {y}"
            # allow y difference between endpoints
            y2 = points[-1][1]
            d = f"M {x1} {y} C {mx} {y} {mx} {y2} {x2} {y2}"
        elif curve == "v":
            (x, y1), (_, y2) = points[0], points[-1]
            my = (y1 + y2) / 2
            d = f"M {x} {y1} C {x} {my} {x} {my} {x} {y2}"
        else:
            d = rounded_path(points, r=12)
        extra = ""
        if dash:
            extra += f' stroke-dasharray="{dash}"'
        if opacity is not None:
            extra += f' opacity="{opacity}"'
        if marker:
            mid = self._marker_id(col)
            extra += f' marker-end="url(#{mid})"'
            if both:
                extra += f' marker-start="url(#{mid}-s)"'
        self.parts.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="{sw}" stroke-linecap="round"{extra}/>')

    @staticmethod
    def _marker_id(hex_color: str) -> str:
        return "arw-" + hex_color.lstrip("#").lower()

    def render(self) -> str:
        defs = self._defs()
        body = "\n".join(self.parts)
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
            f'viewBox="0 0 {self.w} {self.h}">\n<defs>{defs}</defs>\n{body}\n</svg>\n'
        )

    def _defs(self) -> str:
        d: list[str] = []
        d.append(
            '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            '<stop offset="0%" stop-color="#F8FAFF"/><stop offset="55%" stop-color="#F4F7FD"/>'
            '<stop offset="100%" stop-color="#EEF3FC"/></linearGradient>'
        )
        d.append(
            '<linearGradient id="ink" x1="0" y1="0" x2="1" y2="0">'
            '<stop offset="0%" stop-color="#0F172A"/><stop offset="70%" stop-color="#1E3A8A"/>'
            '<stop offset="100%" stop-color="#4F46E5"/></linearGradient>'
        )
        d.append(
            '<filter id="shadow" x="-12%" y="-12%" width="124%" height="132%">'
            '<feDropShadow dx="0" dy="4" stdDeviation="9" flood-color="#1E293B" flood-opacity="0.075"/></filter>'
        )
        d.append(
            '<filter id="shadow-sm" x="-15%" y="-15%" width="130%" height="140%">'
            '<feDropShadow dx="0" dy="2" stdDeviation="4" flood-color="#1E293B" flood-opacity="0.08"/></filter>'
        )
        d.append(
            '<pattern id="dots" width="26" height="26" patternUnits="userSpaceOnUse">'
            '<circle cx="1.4" cy="1.4" r="1.1" fill="#CBD7EE" opacity="0.55"/></pattern>'
        )
        d.append(
            '<radialGradient id="blobA" cx="50%" cy="50%" r="50%">'
            '<stop offset="0%" stop-color="#C7D2FE" stop-opacity="0.55"/><stop offset="100%" stop-color="#C7D2FE" stop-opacity="0"/></radialGradient>'
        )
        d.append(
            '<radialGradient id="blobB" cx="50%" cy="50%" r="50%">'
            '<stop offset="0%" stop-color="#A7F3D0" stop-opacity="0.45"/><stop offset="100%" stop-color="#A7F3D0" stop-opacity="0"/></radialGradient>'
        )
        d.append(
            '<radialGradient id="blobC" cx="50%" cy="50%" r="50%">'
            '<stop offset="0%" stop-color="#FBCFE8" stop-opacity="0.45"/><stop offset="100%" stop-color="#FBCFE8" stop-opacity="0"/></radialGradient>'
        )
        for name, c in PALETTE.items():
            d.append(
                f'<linearGradient id="soft-{name}" x1="0" y1="0" x2="0" y2="1">'
                f'<stop offset="0%" stop-color="{c["tint"]}" stop-opacity="0.55"/>'
                f'<stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.96"/></linearGradient>'
            )
            d.append(
                f'<linearGradient id="bar-{name}" x1="0" y1="0" x2="0" y2="1">'
                f'<stop offset="0%" stop-color="{c["main"]}"/><stop offset="100%" stop-color="{c["dark"]}"/></linearGradient>'
            )
        for name, c in PALETTE.items():
            for suffix, refx, path in (
                ("", 8.6, "M 0.5 1.4 L 9.2 5 L 0.5 8.6 z"),
                ("-s", 1.4, "M 9.5 1.4 L 0.8 5 L 9.5 8.6 z"),
            ):
                d.append(
                    f'<marker id="arw-{c["main"].lstrip("#").lower()}{suffix}" viewBox="0 0 10 10" refX="{refx}" refY="5" '
                    f'markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">'
                    f'<path d="{path}" fill="{c["main"]}"/></marker>'
                )
        return "".join(d)

    def backdrop(self, *, grid=True) -> None:
        self.raw(f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="url(#bg)"/>')
        self.raw(f'<ellipse cx="120" cy="40" rx="420" ry="300" fill="url(#blobA)"/>')
        self.raw(f'<ellipse cx="{self.w - 80}" cy="120" rx="380" ry="300" fill="url(#blobC)"/>')
        self.raw(f'<ellipse cx="{self.w * 0.45:.0f}" cy="{self.h - 20}" rx="520" ry="260" fill="url(#blobB)"/>')
        if grid:
            self.raw(f'<rect x="0" y="0" width="{self.w}" height="{self.h}" fill="url(#dots)"/>')

    def footer(self, text: str, color: str = "#94A3B8") -> None:
        self.text(self.w - 44, self.h - 22, text, size=11.5, weight=550, fill=color, anchor="end")
