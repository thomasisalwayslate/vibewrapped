<p><img src="https://vibewrapped.alt8.app/brand/wordmark-on-black.svg" alt="vibewrapped" width="420"></p>

# vibewrapped

[![PyPI](https://img.shields.io/pypi/v/vibewrapped?color=000000)](https://pypi.org/project/vibewrapped/)
[![Tests](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml/badge.svg)](https://github.com/thomasisalwayslate/vibewrapped/actions/workflows/test.yml)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3b5dc9)
![No dependencies](https://img.shields.io/badge/dependencies-0-3b5dc9)
[![MIT](https://img.shields.io/badge/license-MIT-3b5dc9)](LICENSE)

**Find what you said to AI.**
vibewrapped searches your conversations with Claude Code, Codex, Cursor, OpenCode, Gemini CLI and local
models, on your computer. It opens the exact message where something was said, shows the command that
continues a conversation in its tool, and counts how you work. Free and open source: no account, no
network calls, no AI.

```bash
uvx vibewrapped
```

That opens the app. The first run offers to search what you and your AI said, to show how you work in
numbers, or to look around on made-up data first (`uvx vibewrapped --demo`). Needs
[uv](https://docs.astral.sh/uv/), nothing else.

<p align="center"><img src="https://vibewrapped.alt8.app/media/terminal.gif?v=0.6.0" alt="The app on made-up data: the start screen, a search that finds a decision made in Codex, the conversation open at that message, then the overview" width="820"></p>

```text
  vibewrapped  ›  search  sqlite postgres

  2026-03-14  you  codex · garden-app · pick a database for offline sync
      no [postgres]. [sqlite] on the phone, sync the diff nightly. a server we have
      to run is the thing we're avoiding
      vibewrapped show 7c1e0b52-9d3a-4f61-b8e2-5a0c91d4e7f3 m3fa92c01bd

  2026-02-27  ai   claude-code · garden-app · sketch the sync design
      Option B keeps [Postgres] as the source of truth, with [SQLite] on the device…
      vibewrapped show 41d9a6e0-2b7f-4c38-a1e5-c80d3f6b9a24 m81c04d7a2e
```

Every result says when, in which tool and project it was said, and gives the command that opens the
conversation at that message.

<p align="center"><a href="https://vibewrapped.alt8.app"><b>Website</b></a> · <a href="https://vibewrapped.alt8.app/wrapped"><b>Your Wrapped</b></a> · <sub>Everything shown here is made-up data.</sub></p>

## What people use it for

1. **"What did we decide about the database?"** `vibewrapped search sqlite postgres` finds it in
   whichever tool it was said.
2. **"Where did I leave that?"** `vibewrapped show ID` opens the conversation and, if the tool still has
   it, prints the command that continues it there.
3. **"What do I keep asking AIs to change?"** `vibewrapped voice` counts it, with the messages it came
   from.

## Find

```bash
vibewrapped search sqlite postgres                         # everything you and your AI said
vibewrapped search --me "not what i asked" --project my-app # only what you typed (--ai: only what it answered)
vibewrapped search                                         # no words: your recent conversations
```

One full-text search over every conversation from every tool on your computer, kept copies included.
Narrow it to a project (`--project`), a tool (`--source`) or a period (`--week`, `--year 2025`…). It
matches words, not meanings: search for what you would have typed. The same search is in the app, and
your agent can run it through the [skill](#agents-and-the-skill).

### Supported tools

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

## See

### A conversation, at the message

```text
  pick a database for offline sync  codex · garden-app · 2026-03-14

    11 ai   Postgres gives you sync out of the box; SQLite means writing the merge…
 ▸  12 you  no postgres. sqlite on the phone, sync the diff nightly. a server
            we have to run is the thing we're avoiding
            then: rg -n "sync" src · +1 more
    13 ai   Understood: SQLite on the device, a nightly diff, no server to run…

  this message: vibewrapped show 7c1e0b52-9d3a-4f61-b8e2-5a0c91d4e7f3 m3fa92c01bd

  full transcript: /Users/sam/.codex/sessions/2026/03/14/rollout-2026-03-14T10-22-07-
  7c1e0b52-9d3a-4f61-b8e2-5a0c91d4e7f3.jsonl

  to continue it in Codex:
    cd /Users/sam/code/garden-app && codex resume 7c1e0b52-9d3a-4f61-b8e2-5a0c91d4e7f3
```

`vibewrapped show SESSION MESSAGE` takes the id a search gave, or the start of it, and the message's
reference. It shows the message with what came before and after (`--before`, `--after`, `--full`) and a
one-line summary of what the tools did. A reference doesn't change when the index is rebuilt, so a note,
a commit or an agent can point straight back to it.

### Pick up where you left off

When Claude Code, Codex or OpenCode still has the conversation, `show` ends with the command that
continues it there, as above. vibewrapped only prints it; you run it. It offers one only when the tool's
own log is there, you drove the conversation (not an agent), and the folder it ran in still exists. A
kept copy, or a conversation whose transcript Claude Code deleted, cannot be continued, and `show` says
which it is.

### How you work

<img src="https://vibewrapped.alt8.app/shots/friction.svg?v=0.6.0" alt="vibewrapped friction, from made-up data: themes with your own words as examples, stopped turns, failing commands" width="820">

```bash
uvx vibewrapped profile              # how you write, when you work, how you steer, and what changed
uvx vibewrapped friction             # what you correct, interrupt and reject, in your own words
```

`friction` counts what you say to your AI again and again, for all your work or one project
(`--project my-app`), and shows where you last said it, so you can read it in the conversation. It
counts; it does not conclude. If you want rules out of it, ask your agent: it reads the same messages
and adds nothing to a file until you say yes. Finding corrections is keyword matching, so read it as a
signal ([how it scores](#how-the-numbers-work)).

<img src="https://vibewrapped.alt8.app/shots/profile.svg?v=0.6.0" alt="vibewrapped profile: writing style, rhythm and steering" width="820">

What was observed: how you write, when you work, how many things you juggle, how you steer, and what
changed (the last 30 days against the 30 before). These are counts, not instructions.
`profile --write PATH` saves the report as Markdown.

<img src="https://vibewrapped.alt8.app/shots/limits.svg?v=0.6.0" alt="vibewrapped limits: hits, the typical time until your next prompt, window readings, context compactions and advice" width="820">

Limit hits per tool and window, how long until your next prompt (typically; it is not time spent
waiting), whether you switched to another tool, the hours they usually land in, how full each window got on a typical day, how
often sessions ran out of context, and API errors. Ends with what the numbers say, in a few sentences.

### Voice

<img src="https://vibewrapped.alt8.app/shots/voice.svg?v=0.6.0" alt="vibewrapped voice: how you write with AI and to people" width="820">

`vibewrapped voice --write` saves `voice.md`, a second file for agents that draft an email, a post or
a README in your name. It has:

- what you keep correcting in AI writing ("too formal", "no em dashes", "shorter"), each with how many
  times you asked. It is a count, not a rule: the agent weighs it against who the text is for;
- your habits, measured: sentence length, capitals, contractions, em dashes, exclamation marks,
  emoji, languages, greetings and sign-offs, the words you reach for, British or American spelling;
- the AI favourites you never use ("delve", "leverage", "I hope this finds you well").

Prompts show how you chat with a tool, not how you write to people, so add
`--samples ~/Documents/writing`: plain-text or Markdown files you wrote yourself, only read and
never stored. It never quotes your prompts; `--examples` adds a few short sentences from your samples.

### How the numbers work

- **Hours with AI** are an estimate: every message you typed is credited with the time since your previous
  one (in any tool), capped at 15 minutes. Parallel sessions don't double count, and an hour
  of letting an agent run counts only up to when you last typed.
- **Pushback** is English keyword matching ("no,", "that's wrong", "I said", "undo that", "you
  forgot", …). It misses some and catches false ones; treat it as a signal. On made-up prompts
  written to trip it up, about 7 in 10 of the prompts it flags are pushback and it finds about 6 in
  10 ([the examples](tests/pushback.tsv); `uv run scripts/pushback.py` scores them, and
  `uv run scripts/pushback.py sample` lets you check it on your own history: it writes a new file to label
  each time, and weighs the score back to how rare flagged prompts are in a real history). That is why pushback
  appears in `vibewrapped friction` and never on a card or a slide. Themes count pushback only:
  what you typed after stopping a turn is counted apart.
- **Limit hits** come from the limit messages Claude Code and OpenCode log, and from Codex
  windows reaching 100%. **Typically back after** is the median gap to your next typed message in any
  tool, capped at 12 hours. That gap can hold a night's sleep or other work, so it is never called waiting
  and never added up.
- **Tokens** are counted once per model call. Cache reads usually dominate for agents; they are
  shown separately.
- **Nothing is suggested.** vibewrapped counts and shows where each thing was said. It proposes no rule
  and no line for your HUMAN.md; an agent may help you word one when you ask, and you approve the text.

## Keep

Your history stays on your computer, and you decide what stays at all.

### Your HUMAN.md

A plain Markdown file in which you tell any AI how to work with you. You write or approve every line.
HUMAN.md is an [open convention](https://github.com/thomasisalwayslate/human.md): it works without vibewrapped.

```bash
uvx vibewrapped human                                              # your file, and how to add to it
uvx vibewrapped human --add "Three points at most, then ask." --section Communication
uvx vibewrapped human --connect                                    # hand the file to your agents
```

There are two kinds of statement, and vibewrapped keeps them apart:

- **Observed**: a count from your history, found by matching keywords, such as "130 messages matched the
  pushback words", with the messages it was counted from. Keyword matching misses some and catches false
  ones, so read the messages before you trust the number. It stays in the app. vibewrapped does not turn it
  into a rule.
- **Yours**: a line you wrote, in the wording you chose. Only these are in your HUMAN.md, and you see
  the change before it is saved.

This is what you end up with (from made-up data):

```markdown
# HUMAN.md

How to work with me. I wrote or approved every line of this file.
Nothing here grants permission to act: the rules of the tool and the project come first.

## Communication

- When you need me, ask one short question with the options spelled out.
- Explain the why in plain words, and define a technical term the first time it comes up.
- I run several sessions at once. Start a reply with one line on where this task stands, and end with the single next step.

## Working style

- Do what I asked and no more. Propose extras instead of building them.

## Autonomy

- Ask before you push, deploy, delete or spend money.

## In my own words

- Long lists lose me. Three points at most, then ask.
```

- **The file is yours.** Plain Markdown at `~/.config/human/HUMAN.md` (or `$HUMAN_MD`, or `[human] path`
  in the config). No markers, no statistics, no quotes from your history: it works without vibewrapped.
  Edit it by hand; vibewrapped only ever adds lines you said yes to and never rewrites yours.
- **Nothing inferred.** vibewrapped proposes no line and reads no wish into how you type. What an AI
  may do without asking is only ever written in your own words.
- **Coming from `profile.md`?** What you wrote under "In my own words" is carried over, word for word,
  as part of the first preview. The old file is never changed.

| File | The question it answers |
|---|---|
| `README.md` | What is this project? |
| `AGENTS.md` | How should an agent work on this project? |
| **`HUMAN.md`** | **How should an agent work with this person?** |

### Bring it to your tools

Each tool reads instructions in its own way, and none of them does it for you.
`uvx vibewrapped human --connect` shows what each tool on your computer needs, and says which steps
are yours:

| Tool | How | What you do |
|---|---|---|
| **Claude Code** | loaded every session | one line in `~/.claude/CLAUDE.md`: `@~/.config/human/HUMAN.md`. vibewrapped offers to add it and shows the change first |
| **Codex, OpenCode, Gemini CLI** | one line you add | in your global `AGENTS.md` or `GEMINI.md`: `Before you start, read ~/.config/human/HUMAN.md: it says how to work with me.` It works when the agent opens the file |
| **Cursor** | paste by hand | copy the file into Cursor Settings → Rules → User Rules. It won't update on its own |

With the skill installed (`uvx vibewrapped skill install`), an agent can also read the file itself, and
help you add to it: "Help me turn what I keep repeating into a line in my HUMAN.md."

A tool that runs in the cloud sends your HUMAN.md to its provider with your conversation, like any
other instruction you give it. How closely a tool follows the file depends on the tool and the model;
vibewrapped does not measure that yet. We haven't yet measured whether HUMAN.md improves outcomes.

#### Why not just edit my settings, or use built-in memory?

You can. If you already know what to write and you use one tool, its own settings or memory are enough.
vibewrapped is for finding out what to write: it shows what you keep asking for and correcting across
all your tools, in your own words, lets you read each one where you said it, and leaves you with one
file that is not tied to any tool. Copy it into a tool's own settings if you prefer.

### Keep your history

Claude Code deletes transcripts after **30 days** by default, so vibewrapped can only see your
last month of Claude Code work. To keep more, set this in `~/.claude/settings.json`:

```json
{ "cleanupPeriodDays": 3650 }
```

`vibewrapped doctor` tells you when this applies. Codex and OpenCode keep everything, including
archived sessions.

Or let vibewrapped keep them. It does not unless you ask:

```
vibewrapped keep on
```

From then on, every conversation vibewrapped reads is also copied to `~/.local/share/vibewrapped/kept`,
one file each, readable only by you. When a tool later deletes its log, the conversation stays searchable,
marked as a kept copy. Three things to know:

- A conversation is kept once vibewrapped has read it. There is no background process: run vibewrapped at
  least as often as your tools clean up (30 days for Claude Code by default).
- A tool that is turned off, not found or unreadable is not treated as a deleted conversation, and a kept
  copy is never replaced by a shorter one.
- `vibewrapped keep off` stops copying and deletes nothing. `vibewrapped keep clear` deletes the copies,
  after reading your tools and telling you how many conversations exist only there, or for how many it
  cannot tell.

### Forget: what it can and can't do

```bash
vibewrapped forget 7c1e0b52 --dry-run   # what would go; changes nothing
vibewrapped forget 7c1e0b52             # remove it for good (--undo ID stops forgetting one)
vibewrapped exclude garden-app          # leave a whole project out (--remove reads it again)
```

`forget` removes a conversation from the index, search, reports and the kept copies, and it is not read
again. `exclude` does the same for a whole project. Both show what will go and ask first.

What forgetting can't do: it never changes a tool's own log (it tells you which files are left, so you
can delete them yourself), it cannot reach your backups or anything you already shared or exported, and
freed disk space is not wiped.

### Back up your kept copies

The index is rebuilt from your logs; kept copies are not. If you rely on them, back up
two things together, with whatever you already use to back up files (there is no export command):

- the folder `~/.local/share/vibewrapped/kept`: the conversations;
- the file `~/.local/share/vibewrapped/history.json`: what you forgot and left out, and whether keeping is on.

A backup is a copy vibewrapped cannot reach, so three things follow:

- A backup made before a `forget` still holds that conversation. Delete it there if it must be gone.
- Putting back the `kept` folder alone is safe. At the next build, vibewrapped deletes the copies of what
  your current `history.json` says is forgotten or left out.
- Putting back an older `history.json`, or losing it, is not: it no longer says what you forgot since. Those
  conversations come back into the index if a tool's log or a kept copy still has them. Forget them again.

**Index on a schedule (optional).** vibewrapped has no scheduler and runs nothing in the background. To have
copies made without thinking of it, let your system run `vibewrapped index`, for example every morning with
cron (`crontab -e`; use the path that `which vibewrapped` prints):

```
0 9 * * * /path/to/vibewrapped index >/dev/null 2>&1
```

A computer that is asleep at that hour skips the run; `vibewrapped doctor` shows when the index was last
built. A scheduled run and a command you type at the same moment wait for each other.

## Wrapped

<p align="center"><img src="https://vibewrapped.alt8.app/media/wrapped-card.gif?v=0.6.0" alt="vibewrapped wrapped in a terminal, on made-up data: the card it prints, The Boomerang, with six bars, a signature move and a nemesis" width="620"></p>

```bash
uvx vibewrapped wrapped              # this year (in January, the year that just ended)
uvx vibewrapped wrapped --year 2025  # or --month, --week, --today, --days 90, --all
```

Up to eight slides, only those you have something on: the ring of days you showed up, your hours,
tools, usage limits, how your prompts changed, the smallest prompt that started your longest run, your
archetype and its mark, and a share card. It writes one SVG per slide and a page that opens in your browser, where
**Play** runs the story, **Save video** records it (9:16, 1:1 or 16:9) and **Share** prefills a caption.
Nothing on a slide names a project or quotes a prompt, so it's safe to post. If your tools' logs start
after 1 January, the story says where your history begins. The archetype is a bit of fun, built from
when you work and how you prompt; it says nothing about you as a person.

`uvx vibewrapped card` prints the same thing as a card for your terminal, in six looks (`--style all`).
None of them shows project names or message text; `--style wrapped` is the default.
[See an example](https://vibewrapped.alt8.app/wrapped/example) built from made-up data.

| `character` | `receipt` |
|---|---|
| <img src="https://vibewrapped.alt8.app/shots/card-character.svg?v=0.6.0" alt="character card: archetype, six stat bars, signature move, nemesis and how to work with me" width="400"> | <img src="https://vibewrapped.alt8.app/shots/card-receipt.svg?v=0.6.0" alt="receipt card: itemised totals and a barcode of your year" width="400"> |
| **`tiles`** | **`heatmap`** |
| <img src="https://vibewrapped.alt8.app/shots/card-tiles.svg?v=0.6.0" alt="tiles card: time, tools, limits and you" width="400"> | <img src="https://vibewrapped.alt8.app/shots/card-heatmap.svg?v=0.6.0" alt="heatmap card: a year of activity" width="400"> |

Your archetype (The Boomerang `<`, The Night Shift `)`, The One-Worder `>_`…) is earned by one measured
habit, such as going to another tool and back. It's a bit of fun, built from behaviour only.

## Privacy

- Your logs are only ever **read**. The index is one SQLite file at
  `~/.local/share/vibewrapped/vibewrapped.db`, readable only by you. It holds the text of your messages, so
  search can find them. Delete it any time; it is rebuilt from your logs.
- Conversations you chose to keep (`vibewrapped keep on`) are in `~/.local/share/vibewrapped/kept`, readable
  only by you like the index. They are not rebuilt: back that folder up if you rely on it.
- `vibewrapped forget` removes a conversation from the index, search, reports and the kept copies, and it is
  not read again: only a keyed fingerprint stays, in `history.json`, with no title and no words. vibewrapped
  never changes a tool's own log, and cannot reach backups, copies you made, or files you already exported;
  it tells you which log files are left. Freed disk space is not wiped.
- Your HUMAN.md is a file only you can read, in `~/.config/human`. It holds no statistics and no
  quotes from your history, and nothing is added to it without your yes.
- vibewrapped sends nothing anywhere. No analytics, no update checks, no model calls, no GitHub API:
  commit messages come from `git log` in your own project folders.
- What your AI tools do is up to them. Once you connect your HUMAN.md or the agent skill to a tool that
  runs in the cloud, what that tool reads (the file, or the answer to a question about your history)
  goes to its provider, like the rest of your conversation with it.
- Common API-key formats are masked as `[REDACTED]` while indexing. Tool output and file contents
  are never stored, only a one-line summary of each tool call.
- `vibewrapped card` and `vibewrapped wrapped` leave out project names and message text, so they're safe to share.

## Every command

```bash
uv tool install vibewrapped     # or: pipx install vibewrapped
vibewrapped skill install       # optional: lets Claude Code, Codex and OpenCode use it
```

Installed, you type `vibewrapped` instead of `uvx vibewrapped`. Python 3.12+, no dependencies.
`uvx vibewrapped` keeps working without installing.
`uvx` reuses the version it downloaded first; `uvx vibewrapped@latest` gets the newest one, and
`uv tool upgrade vibewrapped` updates an installed copy.

Not sure what's there? `vibewrapped help` lists every command, and `vibewrapped doctor` shows which
tools it found, how much of each is indexed and what to fix.

It's a plain command-line tool: **no AI, account or API key needed** to run it. The agent skill is
optional, for when you'd rather ask your agent about your own history.

| Command | |
|---|---|
| `vibewrapped` | in a terminal, the app: a start screen, then a list on the left and what you chose beside it; ↑↓ to move, ← → to change the period, enter to go into the pane (↑↓ to scroll, esc to go back). Needs a window of 80 × 24 or larger |
| `vibewrapped search sqlite postgres` | full-text search over everything you and your AI ever said (`--me`, `--ai`, `--project`, `--source`, a period); with no words, your recent conversations |
| `vibewrapped show <session> <message>` | read a past conversation around one message, named by the reference search gives (`--before`, `--after`, `--full`). When its tool still has it, it ends with the command that continues it there |
| `vibewrapped sql "SELECT …"` | query the index directly (read-only) |
| `vibewrapped profile` · `friction` · `limits` · `projects` | how you work, what you keep repeating, where limits stop you, where your hours go |
| `vibewrapped voice` | how you write, for agents writing as you |
| `vibewrapped human` | your HUMAN.md, in your own words: `--add`, `--connect`, `--show`, `--export` |
| `vibewrapped keep` | keep conversations after their tool deletes them: `on`, `off`, `clear`. Off unless you turn it on |
| `vibewrapped forget <session>` | remove a conversation for good and never read it again (`--project`, `--dry-run`, `--undo`) |
| `vibewrapped exclude <project>` | leave a whole project out of the index and the kept copies (`--remove`) |
| `vibewrapped wrapped` | your story as slides, a page and video (`--video`, `--png`) |
| `vibewrapped doctor` | which tools were found, how far back each goes, what is kept or could not be read, and what to fix |
| `vibewrapped help` | every command, grouped; `vibewrapped help limits` for every option of one |

Every report takes `--today`, `--week`, `--month`, `--year [YYYY]`, `--days N`, `--all`, `--source codex`,
`--project NAME` and `--json`. `--demo` runs anything on made-up data.

### Configuration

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

[human]
path = "~/notes/HUMAN.md"             # where your HUMAN.md lives (default ~/.config/human/HUMAN.md)
```

## Agents and the skill

With the skill or the plugin installed, your agent can use your history itself:

- "What did we decide about the auth flow last week?"
- "Did we already try fixing this with a retry?"
- "Catch me up on where we left off in garden-app."
- "Why do I keep hitting my Claude limit, and what should I change?"
- "What do I keep correcting across Claude and Codex?"
- "Help me turn what I keep repeating into a line in my HUMAN.md."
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

## Why I built this

Working with AI kept costing me the same thing: explaining myself again. The step we'd already
decided. Doing more than I asked. Touching files I never mentioned. Every new session started from
zero, and every new tool too.

I'm neurodivergent, and it wore me out. You don't need to be to feel it, though: anyone who works
with AI all day gets tired of repeating themselves.

So I built vibewrapped to find what I had already said, in whichever tool I said it, and to help me
write down how I work, once, for every AI I use. If you know the feeling, it's for you too. *(thomasisalwayslate)*

## Building from source

```bash
uv run python -m unittest discover tests
uv run vibewrapped --demo            # every view on made-up data
uv run scripts/pushback.py           # score the pushback detector on labelled examples
uv run scripts/screenshots.py        # regenerate the README images
uv run scripts/brand.py              # regenerate the logo files and the plugin icon
```

### Forks welcome

This is a personal project, so it doesn't take pull requests. It's MIT licensed: fork it, copy it and
make it yours. [CONTRIBUTING.md](CONTRIBUTING.md) shows how to add another tool in your fork (one
file, no dependencies). Bugs, ideas and feedback go in
[issues](https://github.com/thomasisalwayslate/vibewrapped/issues/new/choose), privacy problems through
[SECURITY.md](SECURITY.md).

## License

MIT © 2026 thomasisalwayslate
