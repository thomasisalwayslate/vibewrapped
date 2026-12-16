<p><img src="https://vibewrapped.alt8.app/brand/wordmark-on-black.svg" alt="vibewrapped" width="420"></p>

# vibewrapped

[![PyPI](https://img.shields.io/pypi/v/vibewrapped?color=000000&cacheSeconds=3600)](https://pypi.org/project/vibewrapped/)
[![Tests](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml/badge.svg)](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3b5dc9)
![No dependencies](https://img.shields.io/badge/dependencies-0-3b5dc9)
[![MIT](https://img.shields.io/badge/license-MIT-3b5dc9)](LICENSE)

**Your year in AI, wrapped.** Which tool did you spend the most time with? How far did one tiny
prompt go? Turn your year with AI coding tools into slides, a video or a terminal card.

```sh
uvx vibewrapped wrapped
```

Open source. Made on your computer. No telemetry. No account. Needs [uv](https://docs.astral.sh/uv/).
Just looking? `uvx vibewrapped wrapped --demo` builds one from made-up data.

<p align="center"><img src="https://vibewrapped.alt8.app/media/wrapped-story.gif?v=0.8.1" alt="The Wrapped story playing, on made-up data: a ring of 224 days, the hours, the tools, the languages, the AI’s side, the limits, prompts growing from 6 to 16 words, one word that started 312 tool calls, The Boomerang, and the share card" width="360"></p>

<p align="center"><a href="https://vibewrapped.alt8.app/wrapped/example">Play the fictional year</a> · <a href="https://vibewrapped.alt8.app/">Website</a></p>

## The slides

**One word. 312 tool calls.** That's what happened in this fictional year. Yours might tell a
different story. See your busiest days, your most-used tools, the languages you built in, what the AI did for you and how your prompts changed. You'll
get an archetype for fun. Slides with too little data stay out.

<p align="center">
<img src="https://vibewrapped.alt8.app/wrapped/example/slide-1.png?v=0.8.1" alt="Slide: a ring of the days you used AI" width="180">
<img src="https://vibewrapped.alt8.app/wrapped/example/slide-4.png?v=0.8.1" alt="Slide: the languages you built in" width="180">
<img src="https://vibewrapped.alt8.app/wrapped/example/slide-5.png?v=0.8.1" alt="Slide: the AI's side, its words, tool calls and models" width="180">
<img src="https://vibewrapped.alt8.app/wrapped/example/slide-10.png?v=0.8.1" alt="Slide: the share card" width="180">
</p>

| Format | What you get | Command |
| --- | --- | --- |
| Story video | 9:16 MP4 at 60 fps, for Instagram, TikTok and Stories | `uvx vibewrapped wrapped --video` |
| Square or wide | 1:1 and 16:9, with a caption | `uvx vibewrapped wrapped --video square` or `--video wide` |
| GIF | for a README or a chat that plays no video (needs ffmpeg) | `uvx vibewrapped wrapped --gif` |
| Images | one 1080×1920 PNG a slide | `uvx vibewrapped wrapped --png --out ./slides --no-open` |

A local page opens in your browser. Play it, save a slide or export a video from there. Command-line
video and PNG export use Chrome, Edge or Chromium.

## Cards

**Or a card, in your terminal.** Try `uvx vibewrapped card --style receipt` or pick from six styles
(`--style all` shows them all). No project names or prompts on any of them. For a day, a week, a
month or a year.

<table>
<tr>
<td align="center"><img src="https://vibewrapped.alt8.app/shots/card-receipt.svg?v=0.8.1" alt="Receipt card" width="400"><br><code>--style receipt</code> · the year, itemised</td>
<td align="center"><img src="https://vibewrapped.alt8.app/shots/card-character.svg?v=0.8.1" alt="Character card" width="400"><br><code>--style character</code> · the archetype and its six bars</td>
</tr>
<tr>
<td align="center"><img src="https://vibewrapped.alt8.app/shots/card-heatmap.svg?v=0.8.1" alt="Heatmap card" width="400"><br><code>--style heatmap</code> · every day of the year</td>
<td align="center"><img src="https://vibewrapped.alt8.app/shots/card-tiles.svg?v=0.8.1" alt="Tiles card" width="400"><br><code>--style tiles</code> · the numbers, in tiles</td>
</tr>
</table>

## Any period

| What you want | Command |
| --- | --- |
| Your year | `uvx vibewrapped wrapped` |
| A calendar year | `uvx vibewrapped wrapped --year 2025` |
| The last 30 days | `uvx vibewrapped wrapped --month` |
| One tool | `uvx vibewrapped wrapped --source codex` |
| One project | `uvx vibewrapped wrapped --project NAME` |

In January it wraps the previous year; use `--year` on its own for the current year. You can also
use `--today`, `--week`, `--days 90` or `--all`. Use `--json` for scripts. In this checkout,
`uv run vibewrapped` opens the same recap.

## You pick what to share

VibeWrapped reads the logs on your computer from Claude Code, Codex, Cursor, OpenCode, Gemini CLI,
Hermes Agent, Goose, Qwen Code, Kimi Code, GitHub Copilot (CLI and VS Code chat), Cline, Roo Code,
Ollama and LM Studio. The recap covers the logs still available, so missing logs leave gaps. Hours
are estimates based on the gaps between your prompts, capped at 15 minutes per gap.

Slides and cards leave out project names and prompt text. Check the dates, tools, models and activity
before you post, or save the whole thing for yourself. The recap is calculated in memory: source
logs, existing indexes and saved conversations are left alone, and earlier exclusions and forgotten
conversations still apply. Slides go in `~/.local/share/vibewrapped/wrapped/` by default, or under
your XDG data directory. If a cloud agent runs the command, its provider can see the output the agent
reads.

## Development

Python 3.12 or newer. No runtime dependencies. Run `uv sync` and `uv run python -m unittest discover tests`.
See [contributing](CONTRIBUTING.md), [security](SECURITY.md) and the [changelog](CHANGELOG.md).
Everything shown here is made-up data.

[MIT licence](LICENSE)
