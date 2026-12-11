"""The Calm terminal look for screenshots and the terminal demo (moss background, soft colours).

The CLI draws with 256-colour codes, which Rich exports as fixed xterm colours; `recolour` swaps those
for the palette the site and slides use. Real terminals keep their own theme.
"""

from rich.terminal_theme import TerminalTheme

BG = "#1D2620"
CALM = TerminalTheme(
    (29, 38, 32), (236, 238, 230),
    [(29, 38, 32), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (205, 213, 204)],
    [(58, 70, 62), (231, 163, 140), (168, 195, 160), (240, 178, 126), (157, 184, 201), (201, 180, 236),
     (157, 184, 201), (236, 238, 230)],
)
SWAP = {
    "#af87ff": "#C9B4EC",  # accent (xterm 141) → a light plum
    "#5f5faf": "#4A6348", "#875fd7": "#6A8A66", "#af5fff": "#8CAA86", "#d75fff": "#A8C3A0",  # bar ramp → sage
    "#8a8a8a": "#A3AFA5",  # muted (245)
    "#d7af5f": "#F0B27E",  # warnings (179) → apricot
    "#444444": "#3A463E",  # rules (238)
    "#afd75f": "#A8C3A0",  # the demo prompt (149) → sage
}


def recolour(svg: str) -> str:
    for old, new in SWAP.items():
        svg = svg.replace(old, new)
    return svg
