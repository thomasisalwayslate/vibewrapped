# vibewrapped

[![PyPI](https://img.shields.io/pypi/v/vibewrapped?color=1d2620)](https://pypi.org/project/vibewrapped/)
[![Tests](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml/badge.svg)](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-a8c3a0)
![No dependencies](https://img.shields.io/badge/dependencies-0-9db8c9)
[![MIT](https://img.shields.io/badge/license-MIT-f0b27e)](LICENSE)

**Teach every AI how you work.** vibewrapped reads the history Claude Code, Codex, Cursor, OpenCode,
Gemini CLI and local models already keep on your computer and writes down how you work: how you prompt, when you
work, what you keep correcting. Every agent you use can read it, so it adapts to you instead of the
other way round. And yes, it also makes you a wrapped to share.

Everything runs on your machine, from the logs your tools already keep. No account, no
telemetry, no network calls.

```bash
uvx vibewrapped                  # a menu: pick a report with the arrow keys
uvx vibewrapped profile          # how you work, what changed, and how an AI should adapt to you
uvx vibewrapped wrapped --week   # your week as a story to share (or --today, --month, --year)
```

<p align="center"><img src="https://vibewrapped.alt8.app/media/terminal.gif" alt="vibewrapped in a terminal: the menu opens, Profile is picked with the arrow keys and prints, then Limits" width="820"></p>
<p align="center"><a href="https://vibewrapped.alt8.app"><b>Website</b></a> · <a href="https://vibewrapped.alt8.app/demo/">Play the live demo</a></p>

<sub>All screenshots use `--demo` data.</sub>

## Why

Working with AI kept costing me the same thing: explaining myself again. The step we'd already
decided. Doing more than I asked. Touching files I never mentioned. Every new session started from
zero, and every new tool too.

I'm neurodivergent, and it wore me out. You don't need to be to feel it, though: anyone who works
with AI all day gets tired of repeating themselves.

So I built vibewrapped to read my own history and write down how I work, once, for every AI I use.
If you know the feeling, it's for you too. *(thomasisalwayslate)*

What it does:

- **A profile of how you work.** Rules your agents read ("do what I asked and no more", "explain the
  why in plain words"), each with the pattern it came from, plus your own words for what numbers
  can't see.
- **Rules from what you keep correcting.** Your pushback, in your own words, turned into rules for a
  repo's `AGENTS.md` or `CLAUDE.md` once you say yes.
- **One memory across every AI.** Search everything you and your AIs ever said, in every tool, so
  no agent asks you about something you already decided.
- **The numbers.** Where your hours go, and how often usage limits and full context windows slow
  you down.
- **A wrapped to share.** Your hours, tools and prompting style as a story, for any period.

## Install

```bash
uv tool install vibewrapped     # or: pipx install vibewrapped
vibewrapped skill install       # lets Claude Code, Codex and OpenCode use it
```

Python 3.12+, no dependencies. `uvx vibewrapped` runs it without installing.
`uvx` reuses the version it downloaded first; `uvx vibewrapped@latest` gets the newest one, and
`uv tool upgrade vibewrapped` updates an installed copy.

Not sure what's there? `vibewrapped help` lists every command, and `vibewrapped doctor` shows which
tools it found, how much of each is indexed and what to fix.

It's a plain command-line tool: **no AI, account or API key needed** to run it. The agent skill is
optional, for when you'd rather ask your agent about your own history.

## What you get

### `vibewrapped profile`: how you work, and how an AI should adapt

<img src="https://vibewrapped.alt8.app/shots/profile.svg" alt="vibewrapped profile: writing style, rhythm, steering and suggested adaptations" width="820">

`vibewrapped profile --write` saves it as Markdown (`~/.local/share/vibewrapped/profile.md`) with an
**In my own words** section for what numbers can't see: what helps you focus, what derails you,
how you like information. That section is kept every time the profile is regenerated.

Run it again later and it shows what changed: the last 30 days against the 30 before, such as
"You push back less on scope: 4 times this month, 8 the month before."

Point your agents at it and they start from how you work instead of from scratch. For Claude
Code, add one line to `~/.claude/CLAUDE.md`:

```
@~/.local/share/vibewrapped/profile.md
```

For Codex, OpenCode and others, paste the **Adapt to me** list into your global `AGENTS.md`; for
Cursor, into User Rules; for Gemini CLI, into `~/.gemini/GEMINI.md`.

> **Tired of re-explaining yourself?** Most people who work with AI all day are, whether or not
> they're ADHD, autistic or dyslexic. The profile turns your patterns into instructions ("answer
> each ask in order", "one question at a time", "explain the why in plain words"). The skill can
> interview you, one question at a time and every question skippable, to add your own words. It
> describes behaviour, never labels: what you share about yourself is up to you, and it stays on
> your machine.

### `vibewrapped voice`: so an AI writes like you

`vibewrapped voice --write` saves `voice.md` next to your profile: how you write, so an agent
drafting an email, a post, a README or a commit message in your name sounds like you. It has:

- do and don't lines from what you keep correcting in AI writing ("too formal", "no em dashes",
  "shorter"), each with how many times you asked;
- your habits, measured: sentence length, capitals, contractions, em dashes, exclamation marks,
  emoji, languages, greetings and sign-offs, the words you reach for, British or American spelling;
- the AI favourites you never use ("delve", "leverage", "I hope this finds you well").

Prompts show how you chat with a tool, not how you write to people, so add
`--samples ~/Documents/writing`: plain-text or Markdown files you wrote yourself, only read and
never stored. It never quotes your prompts; `--examples` adds a few short sentences from your
samples. Your profile already tells agents to follow `voice.md` for anything written in your name.

### `vibewrapped friction`: what you keep correcting

<img src="https://vibewrapped.alt8.app/shots/friction.svg" alt="vibewrapped friction: pushback rate, themes with examples, failing commands" width="820">

What you push back on most, with your own words as examples, for all your work or one project
(`--project my-app`). Ask your agent to turn it into at most five rules for that repo's `AGENTS.md`
or `CLAUDE.md`; it adds nothing until you say yes. Failing commands are listed too.

### `vibewrapped limits`: what your usage limits cost you

<img src="https://vibewrapped.alt8.app/shots/limits.svg" alt="vibewrapped limits: hits, time blocked, window readings, context compactions and advice" width="820">

Limit hits per tool and window, the time until you got going again, whether you switched to
another tool, the hours they usually land in, how full each window got on a typical day, how
often sessions ran out of context, and API errors. Ends with a few plain rules of thumb.

### `vibewrapped wrapped`: your story, any period

<p align="center"><a href="https://vibewrapped.alt8.app/demo/"><img src="https://vibewrapped.alt8.app/media/wrapped-wide.gif" alt="A year of AI coding as a story: hours, tools, usage limits, prompting style and archetype, sliding by like a carousel" width="820"></a></p>
<p align="center"><a href="https://vibewrapped.alt8.app/demo/"><b>Play the live demo</b></a> · <a href="https://vibewrapped.alt8.app/media/wrapped-story.mp4">Story video (9:16)</a></p>

<p align="center"><img src="https://vibewrapped.alt8.app/shots/wrapped/slide-1.svg" alt="intro slide: 2026, your year in AI, wrapped" width="200"> <img src="https://vibewrapped.alt8.app/shots/wrapped/slide-2.svg" alt="hours slide: 841 hours with a monthly chart" width="200"> <img src="https://vibewrapped.alt8.app/shots/wrapped/slide-3.svg" alt="tools slide: your most used tool and model" width="200"> <img src="https://vibewrapped.alt8.app/shots/wrapped/slide-4.svg" alt="limits slide: you hit the wall 31 times" width="200"></p>
<p align="center"><img src="https://vibewrapped.alt8.app/shots/wrapped/slide-5.svg" alt="prompting slide: your typical prompt is 5 words" width="200"> <img src="https://vibewrapped.alt8.app/shots/wrapped/slide-6.svg" alt="archetype slide: the Night-Shift Orchestrator and how your AI should work with you" width="200"> <img src="https://vibewrapped.alt8.app/shots/wrapped/slide-7.svg" alt="share card with every key number" width="200"></p>

Not a once-a-year thing: `--today`, `--week`, `--month`, `--year`, `--days 90` or `--all`. Charts
adapt to the period (hours of the day, days of the week, months of the year), and slides that need
more data are skipped when there isn't enough.

It writes one SVG per slide plus a page that opens in your browser (1080×1920, the story format):

- **▶ Play** runs the story as a ~25-second animation: numbers count up, headlines rise into place,
  bars grow and tiles spring in, and each slide hands over to the next with a panel or circle wipe.
- **Save video** records that animation as MP4 (WebM in browsers that can't record MP4), in your
  browser, with no extra tools.
- **Share** prefills a caption for X, Threads, Bluesky and LinkedIn and copies the share card for you
  to paste. Instagram and TikTok take the video: on a phone it opens the share sheet, on a computer
  it saves the file for you to upload.
- **Save PNG**, **Copy** and **Save all** for single slides.

Pick the shape before saving: **Story 9:16** for Instagram, TikTok and Stories, or **Square 1:1** and
**Wide 16:9**, where the slides slide by like a carousel (better for X, LinkedIn and READMEs).

`--video` records it from the terminal instead: `--video` (story), `--video square` or `--video wide`.
It uses Chrome, Edge or Chromium headless, and ffmpeg if installed to make an H.264 file every app
accepts. Add `--png` to save PNGs straight away if
Chrome, Edge or Chromium is installed. Nothing on a slide names a project or quotes a prompt.

Or just ask your agent: "make my vibewrapped for this week".

### `vibewrapped card`: share it

Six looks, all without project names or message text. Screenshot one, post it.
`--style wrapped` is the default; `--style all` shows every one.

| `character` | `receipt` |
|---|---|
| <img src="https://vibewrapped.alt8.app/shots/card-character.svg" alt="character card: archetype, six stat bars, signature move and nemesis" width="400"> | <img src="https://vibewrapped.alt8.app/shots/card-receipt.svg" alt="receipt card: itemised totals and a barcode of your year" width="400"> |
| **`tiles`** | **`heatmap`** |
| <img src="https://vibewrapped.alt8.app/shots/card-tiles.svg" alt="tiles card: time, tools, limits and you" width="400"> | <img src="https://vibewrapped.alt8.app/shots/card-heatmap.svg" alt="heatmap card: a year of activity" width="400"> |

Your archetype ("The Night-Shift Orchestrator", "The Daylight Deep Diver"…) comes from when you work,
how many projects you juggle and how you prompt. It's a bit of fun, built from behaviour only.

### And

| Command | |
|---|---|
| `vibewrapped` | in a terminal, a menu: pick a report with the arrow keys, change the period with ← → |
| `vibewrapped projects` | hours, sessions and tools per project |
| `vibewrapped search "rate limiting"` | full-text search over everything you and your AI ever said (`--me`, `--ai`) |
| `vibewrapped show <session> <n>` | read a past conversation around one message |
| `vibewrapped doctor` | which tools were found, how much of each is indexed, and what to fix |
| `vibewrapped help` | every command, grouped; `vibewrapped help limits` for every option of one |
| `vibewrapped sql "SELECT …"` | query the index directly (read-only) |

Every report takes `--today`, `--week`, `--month`, `--year`, `--days N`, `--all`, `--source codex`, `--project NAME` and `--json`.

## Ask your agent

With the skill or the plugin installed, your agent can use your history itself:

- "What did we decide about the auth flow last week?"
- "Did we already try fixing this with a retry?"
- "Why do I keep hitting my Claude limit, and what should I change?"
- "Turn my vibewrapped friction into rules for my AGENTS.md."
- "Build my vibewrapped profile and interview me for the rest."
- "Write my standup from yesterday's sessions."
- "Make my vibewrapped for this month and give me the images."

The skill is a plain [`SKILL.md`](skills/vibewrapped/SKILL.md). `vibewrapped skill install` copies it
to `~/.claude/skills` (Claude Code, and OpenCode, which reads that folder too) and `~/.codex/skills`.
Or add this repository as a plugin marketplace and install it as a plugin:

```bash
# Claude Code
claude plugin marketplace add thomasisalwayslate/vibewrapped
claude plugin install vibewrapped@vibewrapped

# Codex
codex plugin marketplace add thomasisalwayslate/vibewrapped
codex plugin add vibewrapped@vibewrapped
```

## Supported tools

| Tool | Reads | Notes |
|---|---|---|
| **Claude Code** | `~/.claude/projects`, `~/.claude/history.jsonl` | sessions, subagents, tokens, limit hits, compactions |
| **Codex** (CLI, IDE, app) | `~/.codex/sessions`, `archived_sessions`, `state_*.sqlite` | tokens, 5-hour and weekly window readings |
| **Cursor** | `Cursor/User/globalStorage/state.vscdb` in your app data folder | agent and chat conversations, models, tool calls; tokens when Cursor logs them |
| **OpenCode** | `~/.local/share/opencode/opencode.db` | any provider, including **Ollama**, **LM Studio** and other local models; cost |
| **Gemini CLI** | `~/.gemini/tmp/*/chats` | sessions, subagents, tokens (cached and thinking too), tool calls, quota errors |
| **Ollama app** | `~/Library/Application Support/Ollama/db.sqlite` | desktop app chats (macOS) |
| **LM Studio** | `~/.lmstudio/conversations` | experimental: the format is undocumented |
| **Anything else** | `~/.local/share/vibewrapped/imports/*.jsonl` | a [simple JSONL format](src/vibewrapped/sources/jsonl.py) for your own scripts and tools |

Using Ollama or LM Studio models through OpenCode, Codex (`--oss`) or another agent? They are
counted through that tool, and the overview shows how much of your work ran on local models.

**Wanted:** Aider, Continue, Goose, Crush, Zed. An adapter is one small file;
see [CONTRIBUTING.md](CONTRIBUTING.md).

### Keep your history

Claude Code deletes transcripts after **30 days** by default, so vibewrapped can only see your
last month of Claude Code work. To keep more, set this in `~/.claude/settings.json`:

```json
{ "cleanupPeriodDays": 3650 }
```

`vibewrapped doctor` tells you when this applies. Codex and OpenCode keep everything, including
archived sessions.

## Privacy

- Your logs are only ever **read**. The index is one SQLite file at
  `~/.local/share/vibewrapped/vibewrapped.db`. Delete it any time; it is rebuilt from your logs.
- Nothing is sent anywhere. No analytics, no update checks, no model calls.
- Common API-key formats are masked as `[REDACTED]` while indexing. Tool output and file contents
  are never stored, only a one-line summary of each tool call.
- `vibewrapped card` and `vibewrapped wrapped` leave out project names and message text, so they're safe to share.

## How the numbers work

- **Hours at the keys**: every message you typed is credited with the time since your previous
  one (in any tool), capped at 15 minutes. Parallel sessions don't double count, and an hour
  of letting an agent run counts only up to when you last typed.
- **Pushback** is English keyword matching ("no", "that's wrong", "I said", "undo", "you forgot",
  …). It misses some and catches a few false ones; treat it as a signal. PRs for other languages
  are welcome.
- **Limit hits** come from the limit messages Claude Code and OpenCode log, and from Codex
  windows reaching 100%. **Time until back** is the gap to your next typed message, capped at
  12 hours.
- **Tokens** are counted once per model call. Cache reads usually dominate for agents; they are
  shown separately.
- **Profile** signals are simple, explainable rules over your messages. Each suggested adaptation
  shows the evidence it came from.

## Configuration

Optional, in `~/.config/vibewrapped/config.toml`:

```toml
[projects]
roots = ["~/clients"]                 # folders whose subfolders are projects (~/projects, ~/code, ~/src… are built in)
aliases = { "old-name" = "new-name" } # merge renamed projects

[sources]
disabled = ["lmstudio"]
paths = { opencode = "/data/opencode/opencode.db" }

[index]
max_age_minutes = 60                  # rebuild before a report when the index is older than this
```

## Development

```bash
uv run python -m unittest discover tests
uv run vibewrapped --demo            # try every view on generated data
uv run scripts/screenshots.py        # regenerate the README images
```

## Forks welcome

This is a personal project, so it doesn't take pull requests. It's MIT licensed: fork it, copy it and
make it yours. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to add another tool in your fork (one
file, no dependencies). Bugs go in [issues](https://github.com/thomasisalwayslate/vibewrapped/issues),
privacy problems through [SECURITY.md](SECURITY.md).

## License

MIT © 2026 thomasisalwayslate
