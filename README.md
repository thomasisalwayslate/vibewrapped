# vibewrapped

**Your year in AI, wrapped.** Which coding tool took up most of your time? How long did your
shortest prompt keep it busy? Make a story from the logs on your computer.

[Play a fictional year](https://vibewrapped.alt8.app/wrapped/example) · [See the slides and cards](https://vibewrapped.alt8.app/)

## Try it

With [uv](https://docs.astral.sh/uv/) installed, try a made-up year first.

```sh
uvx vibewrapped wrapped --demo
```

For your own recap, run this in a terminal.

```sh
uvx vibewrapped wrapped
```

A local page opens in your browser. Play it, save a slide or export a video.
In this checkout, `uv run vibewrapped` opens the same recap.

## Pick a period and format

| What you want | Command |
| --- | --- |
| A calendar year | `uvx vibewrapped wrapped --year 2025` |
| The last 30 days | `uvx vibewrapped wrapped --month` |
| One tool | `uvx vibewrapped wrapped --source codex` |
| A portrait video | `uvx vibewrapped wrapped --video` |
| PNGs in a folder | `uvx vibewrapped wrapped --png --out ./slides --no-open` |
| A terminal receipt | `uvx vibewrapped card --style receipt` |
| All six terminal cards | `uvx vibewrapped card --style all` |

The default is this calendar year, except in January when you get last year. Use `--year`
on its own for the current year. You can also use `--today`, `--week`, `--days 90`, `--all`
or narrow the recap with `--project NAME`. Use `--json` for scripts.

For command-line video or PNG export, install Chrome, Edge or Chromium. Video comes in portrait,
`--video square` and `--video wide`. You can also export directly from the page.

![A terminal card from a fictional year](design/screenshots/card-character.svg)

## What the numbers mean

VibeWrapped reads the available logs from Claude Code, Codex, Cursor, OpenCode, Gemini CLI,
Ollama and LM Studio. Missing logs leave gaps. Estimated hours come from the time between your
messages across tools, capped at 15 minutes per gap. The archetype is for fun.

## What stays on your computer

This checkout calculates the recap in memory. It leaves source logs, existing indexes and
saved conversations alone. It respects previously excluded projects and forgotten conversations.
Slides go in `~/.local/share/vibewrapped/wrapped/` by default, or under your XDG data directory.

Cards and slides omit prompt text and project names. Review dates, usage, tools and model names
before sharing. The CLI has no telemetry. If a cloud agent runs the command, its provider can see
the output the agent reads.

## Development

Python 3.12 or newer. No runtime dependencies. Run `uv sync` and `uv run python -m unittest discover tests`.
See [contributing](CONTRIBUTING.md), [security](SECURITY.md) and the [changelog](CHANGELOG.md)
for changes from 0.6.0.

[MIT licence](LICENSE)
