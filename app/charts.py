"""Tiny server-rendered SVG charts (no JS library). Single-series, so one accent colour,
no legend; values are in <title> tooltips and every chart has a table view next to it."""
from markupsafe import Markup, escape

W, PAD_L, PAD_R, PAD_T, PAD_B = 340, 30, 8, 14, 22


def _frame(h, inner, label):
    return Markup(f'<svg class="chart" viewBox="0 0 {W} {h}" role="img" aria-label="{escape(label)}" '
                  f'preserveAspectRatio="xMidYMid meet">{inner}</svg>')


def bars(points: list[dict], label: str, h: int = 130, unit: str = "") -> Markup:
    """points: [{x: str, y: number, tip: str}]"""
    n = len(points) or 1
    top = max([p["y"] for p in points] + [1])
    plot_h = h - PAD_T - PAD_B
    slot = (W - PAD_L - PAD_R) / n
    bw = max(4.0, slot - 4)  # 4px gap between bars
    parts = []
    for frac in (0.5, 1.0):
        y = PAD_T + plot_h * (1 - frac)
        parts.append(f'<line class="grid" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}"/>'
                     f'<text class="ax" x="{PAD_L - 4}" y="{y + 3:.1f}" text-anchor="end">{_fmt(top * frac)}</text>')
    base = PAD_T + plot_h
    for i, p in enumerate(points):
        x = PAD_L + i * slot + (slot - bw) / 2
        bh = plot_h * p["y"] / top if top else 0
        tip = escape(p.get("tip") or f'{p["x"]}: {p["y"]}{unit}')
        if bh > 0:
            r = min(4, bh, bw / 2)
            # rounded data end, square at the baseline
            parts.append(f'<path class="bar" d="M{x:.1f},{base:.1f} V{base - bh + r:.1f} Q{x:.1f},{base - bh:.1f} {x + r:.1f},{base - bh:.1f} '
                         f'H{x + bw - r:.1f} Q{x + bw:.1f},{base - bh:.1f} {x + bw:.1f},{base - bh + r:.1f} V{base:.1f} Z"><title>{tip}</title></path>')
        parts.append(f'<rect class="hit" x="{PAD_L + i * slot:.1f}" y="{PAD_T}" width="{slot:.1f}" height="{plot_h}"><title>{tip}</title></rect>')
        if i in (0, n - 1) or (n > 6 and i == n // 2):
            parts.append(f'<text class="ax" x="{x + bw / 2:.1f}" y="{h - 6}" text-anchor="middle">{escape(p["x"])}</text>')
    parts.append(f'<line class="base" x1="{PAD_L}" x2="{W - PAD_R}" y1="{base}" y2="{base}"/>')
    return _frame(h, "".join(parts), label)


def rate_line(points: list[dict], label: str, h: int = 140) -> Markup:
    """points: [{x: str, rate: float|None, n: int, good: int}] - None = not enough data (gap)."""
    n = len(points) or 1
    plot_h = h - PAD_T - PAD_B
    step = (W - PAD_L - PAD_R) / max(1, n - 1)
    parts = []
    for frac, cls in ((0, "grid"), (0.5, "ref"), (1, "grid")):
        y = PAD_T + plot_h * (1 - frac)
        parts.append(f'<line class="{cls}" x1="{PAD_L}" x2="{W - PAD_R}" y1="{y:.1f}" y2="{y:.1f}"/>'
                     f'<text class="ax" x="{PAD_L - 4}" y="{y + 3:.1f}" text-anchor="end">{int(frac * 100)}%</text>')
    seg, segs = [], []
    coords = []
    for i, p in enumerate(points):
        x = PAD_L + i * step
        if p["rate"] is None:
            if seg:
                segs.append(seg)
            seg = []
            coords.append(None)
            continue
        y = PAD_T + plot_h * (1 - p["rate"])
        seg.append((x, y))
        coords.append((x, y))
    if seg:
        segs.append(seg)
    for s in segs:
        if len(s) > 1:
            parts.append('<polyline class="line" points="' + " ".join(f"{x:.1f},{y:.1f}" for x, y in s) + '"/>')
    last_i = max([i for i, c in enumerate(coords) if c] + [-1])
    for i, (p, c) in enumerate(zip(points, coords)):
        x = PAD_L + i * step
        tip = escape(f'{p["x"]}: ' + (f'{p["good"]}/{p["n"]} went well ({round(p["rate"] * 100)}%)' if c
                                      else f'{p["n"]} rated item(s), not enough data'))
        if c:
            parts.append(f'<circle class="dot" cx="{c[0]:.1f}" cy="{c[1]:.1f}" r="4"><title>{tip}</title></circle>')
            if i == last_i:
                parts.append(f'<text class="val" x="{c[0] - 6:.1f}" y="{c[1] - 8:.1f}" text-anchor="end">{round(p["rate"] * 100)}%</text>')
        parts.append(f'<rect class="hit" x="{x - step / 2:.1f}" y="{PAD_T}" width="{step:.1f}" height="{plot_h}"><title>{tip}</title></rect>')
        if i in (0, n - 1) or i == n // 2:
            parts.append(f'<text class="ax" x="{x:.1f}" y="{h - 6}" text-anchor="middle">{escape(p["x"])}</text>')
    return _frame(h, "".join(parts), label)


def _fmt(v):
    return str(int(v)) if float(v).is_integer() else f"{v:.1f}"
