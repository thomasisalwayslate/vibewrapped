"""vibewrapped's mark: the name in half-block letters, and in plain ASCII for the app's start screen.

The half-block letters make the slides' corner mark, the favicon and the plugin icon (one soft colour a
letter: Wrapped's colours, until its palette is redrawn). The ASCII letters open the app, in blue.
"""

from __future__ import annotations

# Three terminal rows a letter; ▀ is the top half of a cell, ▄ the bottom half, █ both.
LETTERS = {
    "v": ["▄  ▄", "█  █", "▀▄▄▀"], "i": ["▀", "█", "█"], "b": ["█▄▄▄", "█  █", "█▄▄█"],
    "e": ["▄▄▄▄", "█▄▄█", "█▄▄▄"], "w": ["▄   ▄", "█ ▄ █", "▀▄▀▄▀"], "r": ["▄▄▄", "█  ", "█  "],
    "a": ["▄▄▄▄", "▄▄▄█", "█▄▄█"], "p": ["▄▄▄▄", "█▄▄█", "█   "], "d": ["▄▄▄█", "█  █", "█▄▄█"],
}
# The same name in plain ASCII, slanted, for the app's start screen: six rows, neighbours sharing a stroke.
ASCII = [
    r"        _  __                                                  __",
    r" _   __(_)/ /_  ___  _      ___________ _____  ____  ___  ____/ /",
    r"| | / / // __ \/ _ \| | /| / / ___/ __ `/ __ \/ __ \/ _ \/ __  /",
    r"| |/ / // /_/ /  __/| |/ |/ / /  / /_/ / /_/ / /_/ /  __/ /_/ /",
    r"|___/_//_.___/\___/ |__/|__/_/   \__,_/ .___/ .___/\___/\__,_/",
    r"                                     /_/   /_/",
]
ACCENT = "#FF5C38"  # where you are and what needs you, in everything that is not Wrapped; black text goes on it
# What you read is blue: four steps from navy to sky for charts, a grey-blue for a fourth series, and the
# near-white that goes on navy. Each with the nearest of a terminal's 256 colours.
NAVY, DEEP, BLUE, SKY, STEEL, PAPER = "#29366F", "#3B5DC9", "#41A6F6", "#73EFF7", "#94B0C2", "#F4F4F4"
NEAREST = {ACCENT: 202, NAVY: 60, DEEP: 62, BLUE: 75, SKY: 123, STEEL: 110, PAPER: 255}
HEX = ["#A8C3A0", "#9DB8C9", "#C9B4EC", "#F0B27E"]  # sage, mist, lilac, apricot: the slides and the icon
BLACK, WHITE = "#000000", "#FFFFFF"


def cells(word: str) -> int:
    """How many terminal cells wide the word is, with one blank cell between letters."""
    return sum(len(LETTERS[c][0]) for c in word) + len(word) - 1


def _boxes(grid: list[str]) -> list[tuple[int, int, int, int]]:
    """Filled pixels as few rectangles as possible (x, y, w, h): runs in a row, stacked when rows match.
    One shape per run keeps edges clean: no hairlines between blocks."""
    runs: dict[tuple[int, int], list[int]] = {}  # (x, w) -> rows
    for y, row in enumerate(grid):
        x = 0
        while x < len(row):
            if row[x] != " ":
                w = 1
                while x + w < len(row) and row[x + w] != " ":
                    w += 1
                runs.setdefault((x, w), []).append(y)
                x += w
            else:
                x += 1
    out = []
    for (x, w), ys in runs.items():
        start = prev = ys[0]
        for y in ys[1:] + [None]:
            if y is not None and y == prev + 1:
                prev = y
                continue
            out.append((x, start, w, prev - start + 1))
            if y is not None:
                start = prev = y
    return out


def _halves(glyph: list[str]) -> list[str]:
    """A letter's three rows of half blocks as six rows of pixels."""
    return [("".join("#" if ch == "█" or ch == ("▄" if lower else "▀") else " " for ch in glyph[half // 2]))
            for half in range(6) for lower in [half % 2]]


def rects(word: str, x: float, y: float, cw: float, ch: float, colors: list[str] | None = None) -> list[str]:
    """The word as SVG rectangles, each cell cw × ch: three rows of cells, six rows of half blocks."""
    colors = colors or HEX
    out, col = [], 0
    for i, letter in enumerate(word):
        glyph = LETTERS[letter]
        for bx, by, bw, bh in _boxes(_halves(glyph)):
            out.append(f'<rect x="{x + (col + bx) * cw:.2f}" y="{y + by * ch / 2:.2f}" width="{bw * cw:.2f}" '
                       f'height="{bh * ch / 2:.2f}" fill="{colors[i % len(colors)]}"/>')
        col += len(glyph[0]) + 1
    return out


def svg(word: str = "vibewrapped", cw: float = 6, ch: float = 10, pad: float = 0, bg: str | None = None) -> str:
    """A standalone SVG of the word."""
    w, h = cells(word) * cw + 2 * pad, 3 * ch + 2 * pad
    back = f'<rect width="{w:g}" height="{h:g}" fill="{bg}"/>' if bg else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:g} {h:g}" width="{w:g}" height="{h:g}" '
            'shape-rendering="crispEdges">'
            f'{back}{"".join(rects(word, pad, pad, cw, ch))}</svg>')


# The icon: a V drawn in square pixels, stepping through the four colours from the top down.
V = ["##   ##", "##   ##", " ## ## ", " ## ## ", "  ###  "]
V_ROWS = [0, 0, 1, 2, 3]  # which colour each row takes


def icon(size: int = 512, bg: str = BLACK, radius: float = 0.22) -> str:
    """The app icon: the pixel V, centred on black."""
    px = size * 0.56 / len(V[0])
    x0, y0 = (size - len(V[0]) * px) / 2, (size - len(V) * px) / 2
    parts = []
    for y, row in enumerate(V):
        for bx, _, bw, _ in _boxes([row]):
            parts.append(f'<rect x="{x0 + bx * px:.2f}" y="{y0 + y * px:.2f}" width="{bw * px:.2f}" '
                         f'height="{px:.2f}" fill="{HEX[V_ROWS[y]]}"/>')
    r = size * radius
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" width="{size}" height="{size}">'
            f'<rect width="{size}" height="{size}" rx="{r:g}" fill="{bg}"/>'
            f'<g shape-rendering="crispEdges">{"".join(parts)}</g></svg>')
