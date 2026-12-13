"""The terminal look for screenshots and the terminal demo: a plain black window with the soft colours inside.

The CLI draws with 256-colour codes, which Rich exports as fixed xterm colours; `recolour` swaps those
for the palette the site and slides use. Real terminals keep their own theme.
"""

import re
from html import escape, unescape

from rich.console import Console
from rich.terminal_theme import TerminalTheme

BG = "#000000"  # plain black, like the site; a hairline and the title bar set the window apart
CALM = TerminalTheme(
    (0, 0, 0), (242, 242, 242),
    [(0, 0, 0), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (214, 214, 214)],
    [(58, 58, 58), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (242, 242, 242)],
)
SWAP = {
    "#d7afff": "#C9B4EC",  # accent and the brightest bars (xterm 183) → lilac
    "#5f5f87": "#4B4460", "#8787af": "#716591", "#afafd7": "#9C8BC0",  # the rest of the bar ramp, in lilac
    "#afd7af": "#A8C3A0", "#87afd7": "#9DB8C9", "#ffaf87": "#F0B27E",  # sage, mist, apricot (151, 110, 216)
    "#8a8a8a": "#A3A3A3",  # muted (245)
    "#444444": "#3A3A3A",  # empty days in the activity grid (238)
    "#afd75f": "#A8C3A0",  # the shell prompt (149) → sage
}


def recolour(svg: str) -> str:
    for old, new in SWAP.items():
        svg = svg.replace(old, new)
    return svg


# Block characters, as the part of their cell they fill: (from the top, height), in eighths.
BLOCKS = {"▀": (0, 4), **{ch: (8 - n, n) for n, ch in enumerate("▁▂▃▄▅▆▇█", 1)}}
_TEXT = re.compile(r'<text class="([\w-]+)" x="([\d.]+)" y="([\d.]+)" textLength="[\d.]+" clip-path="([^"]*)">([^<]*)</text>')


def blocks(svg: str) -> str:
    """Block characters as exact rectangles. A font draws them a little short of the cell, which leaves a
    hairline between two rows of blocks; a terminal fills the cell, and so does this."""
    fills = dict(re.findall(r"\.([\w-]+) \{ fill: (#[0-9a-fA-F]{6})", svg))

    def draw(m: re.Match) -> str:
        cls, x, y, clip, text = m[1], float(m[2]), float(m[3]), m[4], unescape(m[5])
        if cls not in fills or not any(ch in BLOCKS for ch in text):
            return m[0]
        top, out, i = y - 20 + 1.5, [], 0  # where Rich puts the line's own background
        while i < len(text):
            n = 1
            while i + n < len(text) and text[i + n] == text[i]:
                n += 1
            if text[i] in BLOCKS:
                at, tall = BLOCKS[text[i]]
                out.append(f'<rect fill="{fills[cls]}" x="{x + i * CHAR_W:.2f}" y="{top + at * LINE_H / 8:.2f}" '
                           f'width="{n * CHAR_W:.2f}" height="{tall * LINE_H / 8 + 0.25:.2f}" shape-rendering="crispEdges"/>')
            i += n
        rest = "".join("\xa0" if ch in BLOCKS else ch for ch in text)
        if rest.strip("\xa0 "):  # what is left of the line stays text, where it was
            out.append(f'<text class="{cls}" x="{x:g}" y="{y:g}" textLength="{len(rest) * CHAR_W:g}" clip-path="{clip}">'
                       + escape(rest).replace("\xa0", "&#160;").replace(" ", "&#160;") + "</text>")
        return "".join(out)

    return _TEXT.sub(draw, svg)


# A plain macOS Terminal window in place of Rich's own frame (which adds a white outline and a web font).
TITLE_BAR, PAD_X, PAD_TOP, PAD_BOTTOM = 44, 24, 18, 22
X0, Y0 = PAD_X, TITLE_BAR + PAD_TOP  # where the text starts
CHAR_W, LINE_H = 12.2, 24.4  # Rich's grid for 20px text
WINDOW = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 @W@ @H@" width="@W@" height="@H@">
<style>
.{unique_id}-matrix {{ font-family: "SF Mono", Menlo, Monaco, Consolas, monospace; font-size: {char_height}px;
  line-height: {line_height}px; font-variant-east-asian: full-width; }}
.{unique_id}-title {{ font: 600 20px -apple-system, "SF Pro Text", "Helvetica Neue", Arial, sans-serif; }}
{styles}
</style>
<defs><clipPath id="{unique_id}-clip-terminal"><rect x="0" y="0" width="@CW@" height="@CH@"/></clipPath>
<clipPath id="{unique_id}-window"><rect width="@W@" height="@H@" rx="@R@"/></clipPath>
{lines}
</defs>
<g clip-path="url(#{unique_id}-window)">
<rect width="@W@" height="@H@" fill="@BG@"/>
<rect width="@W@" height="@TB@" fill="#161616"/>
<rect y="@TB@" width="@W@" height="1" fill="#262626"/>
<circle cx="30" cy="22" r="7" fill="#FF5F57"/><circle cx="54" cy="22" r="7" fill="#FEBC2E"/><circle cx="78" cy="22" r="7" fill="#28C840"/>
<text class="{unique_id}-title" x="@MID@" y="29" text-anchor="middle" fill="#A3A3A3">@TITLE@</text>
<g transform="translate(@X0@, @Y0@)" clip-path="url(#{unique_id}-clip-terminal)">
{backgrounds}
<g class="{unique_id}-matrix">
{matrix}
</g>
</g>
</g>
@EDGE@
</svg>
"""


def window(console: Console, title: str, *, rounded: bool = True, soft: bool = True) -> str:
    """Export a recorded Rich console as an SVG of a simple Mac terminal window, in the terminal colours.

    Square corners (`rounded=False`) for video and GIF frames, where the corners can't be transparent.
    `soft=False` keeps the colours as they were drawn: the app, recorded with every colour, is already in its own."""
    text = console.export_text(clear=False)  # count blank lines too: the terminal demo pads every command to one height
    lines = text.count("\n") + (not text.endswith("\n"))
    cw, ch = round(console.width * CHAR_W, 1), round(lines * LINE_H, 1)
    w, h = round(cw + 2 * PAD_X), round(Y0 + ch + PAD_BOTTOM)
    svg = console.export_svg(title=title, theme=CALM, code_format=WINDOW)
    edge = f'<rect x="0.5" y="0.5" width="{w - 1}" height="{h - 1}" rx="10" fill="none" stroke="#2E2E2E"/>'
    for key, value in {"EDGE": edge if rounded else "", "W": w, "H": h, "CW": cw, "CH": ch, "R": 10 if rounded else 0,
                       "BG": BG, "TB": TITLE_BAR,
                       "MID": w / 2, "TITLE": escape(title), "X0": X0, "Y0": Y0}.items():
        svg = svg.replace(f"@{key}@", str(value))
    svg = blocks(svg)
    return recolour(svg) if soft else svg
