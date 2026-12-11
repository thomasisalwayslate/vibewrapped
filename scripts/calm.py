"""The terminal look for screenshots and the terminal demo: a black window with the soft colours inside.

The CLI draws with 256-colour codes, which Rich exports as fixed xterm colours; `recolour` swaps those
for the palette the site and slides use. Real terminals keep their own theme.
"""

from html import escape

from rich.console import Console
from rich.terminal_theme import TerminalTheme

BG = "#1D1A24"  # the site's ink, one step up, so the window still shows on the ink sections
CALM = TerminalTheme(
    (29, 26, 36), (246, 243, 238),
    [(29, 26, 36), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (217, 212, 224)],
    [(52, 48, 63), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (246, 243, 238)],
)
SWAP = {
    "#af87ff": "#C9B4EC",  # accent (xterm 141) → lilac
    "#5f5faf": "#4A6348", "#875fd7": "#6A8A66", "#af5fff": "#8CAA86", "#d75fff": "#A8C3A0",  # bar ramp → sage
    "#8a8a8a": "#A9A3B4",  # muted (245)
    "#d7af5f": "#F0B27E",  # warnings (179) → apricot
    "#444444": "#34303F",  # rules (238)
    "#afd75f": "#A8C3A0",  # the demo prompt (149) → sage
}


def recolour(svg: str) -> str:
    for old, new in SWAP.items():
        svg = svg.replace(old, new)
    return svg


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
<rect width="@W@" height="@TB@" fill="#2A2631"/>
<rect y="@TB@" width="@W@" height="1" fill="#121016"/>
<circle cx="31" cy="22" r="9" fill="#FF5F57"/><circle cx="61" cy="22" r="9" fill="#FEBC2E"/><circle cx="91" cy="22" r="9" fill="#28C840"/>
<text class="{unique_id}-title" x="@MID@" y="29" text-anchor="middle" fill="#A9A3B4">@TITLE@</text>
<g transform="translate(@X0@, @Y0@)" clip-path="url(#{unique_id}-clip-terminal)">
{backgrounds}
<g class="{unique_id}-matrix">
{matrix}
</g>
</g>
</g>
</svg>
"""


def window(console: Console, title: str, *, rounded: bool = True) -> str:
    """Export a recorded Rich console as an SVG of a simple Mac terminal window, in the terminal colours.

    Square corners (`rounded=False`) for video and GIF frames, where the corners can't be transparent."""
    text = console.export_text(clear=False)  # count blank lines too: the terminal demo pads every command to one height
    lines = text.count("\n") + (not text.endswith("\n"))
    cw, ch = round(console.width * CHAR_W, 1), round(lines * LINE_H, 1)
    w, h = round(cw + 2 * PAD_X), round(Y0 + ch + PAD_BOTTOM)
    svg = console.export_svg(title=title, theme=CALM, code_format=WINDOW)
    for key, value in {"W": w, "H": h, "CW": cw, "CH": ch, "R": 12 if rounded else 0, "BG": BG, "TB": TITLE_BAR,
                       "MID": w / 2, "TITLE": escape(title), "X0": X0, "Y0": Y0}.items():
        svg = svg.replace(f"@{key}@", str(value))
    return recolour(svg)
