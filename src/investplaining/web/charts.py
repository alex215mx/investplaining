"""Minimal inline-SVG horizontal bar charts. No JS charting library --
small enough to hand-roll, server-rendered, with native <title> tooltips
for the hover layer. Colors follow the validated default palette (see the
dataviz skill): fixed categorical hue order (fold past 8 series to
"Other"), diverging blue/red for signed values like P&L.
"""

import html

CATEGORICAL = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
DIVERGING_POS = "#257de0"  # gain
DIVERGING_NEG = "#ec4647"  # loss
INK_SECONDARY = "#666666"
GRIDLINE = "#e7e7e7"
LABEL_ON_FILL = "#ffffff"
LABEL_ON_FILL_DARK_TEXT = {"#f2a600", "#ee7fac"}  # yellow/magenta-ish need dark text


def _esc(s) -> str:
    return html.escape(str(s))


def categorical_bar_chart(items: list[tuple[str, float]], value_fmt="${:,.0f}", width=640, max_items=8) -> str:
    """items: [(label, value), ...] sorted descending by value. Folds
    anything past max_items into a single 'Other' bar."""
    if not items:
        return "<p class='empty'>No data.</p>"

    items = sorted(items, key=lambda kv: -kv[1])
    if len(items) > max_items:
        head = items[: max_items - 1]
        other_total = sum(v for _, v in items[max_items - 1 :])
        items = head + [("Other", other_total)]

    max_val = max(v for _, v in items) or 1
    row_h = 28
    gap = 10
    label_w = 90
    bar_area = width - label_w - 90
    svg_height = len(items) * (row_h + gap)

    rows = []
    for i, (label, value) in enumerate(items):
        color = CATEGORICAL[i % len(CATEGORICAL)]
        bar_w = max(2, (value / max_val) * bar_area)
        y = i * (row_h + gap)
        text_color = "#0b0b0b" if color in LABEL_ON_FILL_DARK_TEXT else LABEL_ON_FILL
        rows.append(
            f'<g>'
            f'<title>{_esc(label)}: {_esc(value_fmt.format(value))}</title>'
            f'<text x="{label_w - 8}" y="{y + row_h/2 + 4}" text-anchor="end" '
            f'font-size="13" fill="{INK_SECONDARY}">{_esc(label)}</text>'
            f'<rect x="{label_w}" y="{y}" width="{bar_w:.1f}" height="{row_h}" rx="4" fill="{color}"/>'
            f'<text x="{label_w + bar_w + 8}" y="{y + row_h/2 + 4}" font-size="13" fill="#191919">'
            f'{_esc(value_fmt.format(value))}</text>'
            f'</g>'
        )

    return (
        f'<svg viewBox="0 0 {width} {svg_height}" width="100%" height="{svg_height}" '
        f'role="img" aria-label="bar chart">{"".join(rows)}</svg>'
    )


def diverging_bar_chart(items: list[tuple[str, float]], value_fmt="${:+,.0f}", width=640) -> str:
    """items: [(label, signed_value), ...]. Blue for >=0, red for <0,
    bars grow from a center zero line so direction reads at a glance."""
    if not items:
        return "<p class='empty'>No data.</p>"

    items = sorted(items, key=lambda kv: -kv[1])
    max_abs = max(abs(v) for _, v in items) or 1
    row_h = 28
    gap = 10
    label_w = 150
    center_x = label_w + (width - label_w - 90) / 2
    half_w = (width - label_w - 90) / 2
    svg_height = len(items) * (row_h + gap)

    rows = [f'<line x1="{center_x}" y1="0" x2="{center_x}" y2="{svg_height}" stroke="{GRIDLINE}" stroke-width="1"/>']
    for i, (label, value) in enumerate(items):
        color = DIVERGING_POS if value >= 0 else DIVERGING_NEG
        bar_w = max(2, (abs(value) / max_abs) * half_w)
        y = i * (row_h + gap)
        x = center_x if value >= 0 else center_x - bar_w
        label_x = center_x - half_w - 8
        label_text = _esc(value_fmt.format(value))

        # Put the value label inside the bar (in white) when there's room;
        # otherwise it'd collide with the category label on short/negative
        # bars that nearly fill the available half-width.
        fits_inside = bar_w > 48
        if fits_inside:
            value_x = (x + bar_w - 8) if value >= 0 else (x + 8)
            anchor = "end" if value >= 0 else "start"
            value_fill = "#ffffff"
        else:
            value_x = (center_x + bar_w + 8) if value >= 0 else (center_x - bar_w - 8)
            anchor = "start" if value >= 0 else "end"
            value_fill = "#191919"

        rows.append(
            f'<g>'
            f'<title>{_esc(label)}: {label_text}</title>'
            f'<text x="{label_x}" y="{y + row_h/2 + 4}" text-anchor="end" '
            f'font-size="13" fill="{INK_SECONDARY}">{_esc(label)}</text>'
            f'<rect x="{x:.1f}" y="{y}" width="{bar_w:.1f}" height="{row_h}" rx="4" fill="{color}"/>'
            f'<text x="{value_x}" y="{y + row_h/2 + 4}" text-anchor="{anchor}" font-size="13" fill="{value_fill}">'
            f'{label_text}</text>'
            f'</g>'
        )

    return (
        f'<svg viewBox="0 0 {width} {svg_height}" width="100%" height="{svg_height}" '
        f'role="img" aria-label="diverging bar chart">{"".join(rows)}</svg>'
    )
