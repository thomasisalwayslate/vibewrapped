# Changelog

Every release of vibewrapped. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html): a fix bumps the
last number, a new feature the middle one, and a change that breaks how you use it the first.

## [Unreleased]

### Added

- `vibewrapped human`: your HUMAN.md, one plain Markdown file that tells any AI how to work with you. It
  shows each suggestion from your history with what it was read from (a count, and your own words when it
  comes from something you said), and adds only the ones you say yes to, after showing the change. The file is yours: no markers, no statistics, no quotes, nothing that needs
  vibewrapped. It lives in `~/.config/human/HUMAN.md` (or `$HUMAN_MD`, or `[human] path` in the config).
  `--interview` writes it from a few questions, with or without any history; `--add` adds a line of your
  own; `--connect` shows how each tool reads it and says which steps are manual; `--export` copies it;
  `--json`, `--accept`, `--dismiss` and `--dry-run` are there for agents.
- What you wrote under "In my own words" in an older `profile.md` is carried into your first HUMAN.md, word
  for word, as part of the preview. `profile.md` is never changed or deleted.
- Objects from `--json` carry `schema_version`.
- A wrapped to look at before installing anything: vibewrapped.alt8.app/wrapped/example is the page
  `vibewrapped wrapped` builds, from made-up data, and it says so. `wrapped --demo` builds the same page.
- The page of slides ends by pointing to `vibewrapped human`.
- Started with `uvx` and not installed, every next step, the help, the checks and the errors say
  `uvx vibewrapped …`, the command that works for you; `vibewrapped help` then ends with how to install it.

### Changed

- Suggestions never give an AI more freedom. "Make routine decisions yourself" and "don't re-ask" are no
  longer suggested from how you prompt; what an AI may do without asking is a question only you answer, in
  your own words. Every suggestion has a stable id.
- Once you have a HUMAN.md, `profile --write` no longer rewrites `profile.md`, so there is one place for
  instructions. `profile` stays as the report of what was observed; `profile --write PATH` still saves it.
- The app and `vibewrapped help` open on how you work and your HUMAN.md; your activity and Wrapped follow. A
  first run offers to discover how you work from your history, to answer a few questions (which needs no
  history), to look around on made-up data, or to see your Wrapped.
- A new look in the terminal: orange and blue, on your terminal's own background. Orange (#FF5C38) is where
  you are and what needs you: the row you are on (black text on orange), a limit nearly reached, the words a
  search matched, the suggestion waiting for your answer. Blue is what you read: the activity grid, the bars,
  the hours of your day, headings, and the lines about to be saved to your HUMAN.md. The four pastels are
  gone from the app and the reports; Wrapped's cards and slides keep their own colours. A terminal with a
  light background that says so (`COLORFGBG`) gets the blues the other way round.
- The app opens on a start screen in its own two panes: on the left the logo (white on blue, as on the
  website) and how much it has read, on the right the four screens people open most, each with its number
  once it is read. A first run says there what it found and that nothing leaves this computer. It replaces
  the old welcome.
- The app is one screen of panes: the list on the left, with a number beside a row once it is read (hours,
  limit hits, suggestions waiting), what you chose beside it, and the keys that work on the last line. Moving
  through the list shows each screen at once; enter or tab goes into the pane to scroll it, and esc comes
  back. The overview is drawn for the app: the numbers, the year as a grid, your tools beside the hours of
  your day, and your limits. Resizing the window redraws at once (macOS and Linux). In a window smaller
  than 80 × 24 the app says so and waits for a larger one. `/` searches from anywhere.
- HUMAN.md is reviewed inside the app, one suggestion at a time, with what it was read from: `a` adds it, `e`
  rewords it, `s` skips it, `n` never shows it again. Beside it is the file as it would be saved, with the
  new lines marked. Nothing is written until `w`; in a narrow window the first `w` shows the file and the
  second saves it. Quitting with lines not saved says so once. The questions only you can answer follow the
  suggestions, and `i` and `c` open the interview and the hand-over to your agents.
- Reviewing a suggestion shows what was observed and what is suggested on two labelled lines, and suggestions
  that come from your own words are shown first, each quote once. Typing in lowercase no longer suggests
  anything about the replies you want.
- The website's front page is short and black and white, with one scale of blue: the line, the command, the
  app running from its start screen, what is inside, HUMAN.md, Wrapped and five questions. Wrapped's page
  keeps its own colours.
- The website has three more pages. HUMAN.md: what the file is, how a line gets in, how each tool reads it, and
  what is and isn't known about whether such a file helps, with the studies linked. Docs: every command, the
  supported tools, how the numbers work and privacy. About: why it exists and what it holds to.
- The website and the README lead with how you work with AI and your HUMAN.md, say which statements are
  observed, suggested or yours, and say what a connected cloud tool sees. Wrapped has its own page at
  vibewrapped.alt8.app/wrapped.
- `human --connect` says what a tool that runs in the cloud does with the file.
- The time after a usage limit is no longer called waiting. The gap until your next prompt can hold a night's
  sleep or other work, so `limits`, the cards and the Wrapped slide now say "typically back after" with the
  median gap, and the total of "hours waiting" is gone. In `limits --json` and the wrapped story,
  `median_wait_minutes` is now `median_minutes_until_next_prompt` and `blocked_hours` is removed.
- The Wrapped slide about how you prompt states what was counted and no longer says what it means about you.
- A suggestion says which period its count covers: in the review, and as `period` in `human --json`.
- Corrections about how something reads (too formal, emoji, exclamation marks) count as wording, where some
  were counted as scope.
- Nothing made to be shared shows pushback any more: not the cards, the slides, the share text or
  `card --json` (which now has `turns_stopped` in place of `pushback_rate`). Pushback is matched on keywords
  and has not been checked against labelled examples yet, so it stays in `vibewrapped friction`. Turns you
  stopped, which the tools log as events, are shown instead.
- The signature move on the character card and the archetype slide is a measured habit with its number
  ("Session hopping · 26% of prompts switch session"), where it used to be your most used verb.
- The character card ends with three lines on how to work with you, `vibewrapped wrapped` prints that card
  and points to `vibewrapped human`, and cards and slides link to vibewrapped.alt8.app.
- A story made with `--demo` is saved apart from your own.
- Pushback detection looks for words aimed at the reply ("you forgot", "that's not what", "undo that", an
  opening "no,") where it used to match a word anywhere, so "add a stop button", "never log passwords" and
  "implement undo" no longer count, and text in quotes is ignored. On labelled made-up prompts written after
  the change, 71% of what it flags is pushback (was 47%) and it finds 60% of it (was 35%):
  `tests/pushback.tsv`, scored by `uv run scripts/pushback.py`. Your index is rebuilt once to apply it, so
  the pushback numbers in `friction` will change.
- `--year` is now a calendar year: this year so far, or the one you name (`--year 2025`). It used to mean the
  last 365 days while the wrapped slides called that "2026". `--days 365` still gives the rolling year, named
  "365 days". `vibewrapped wrapped` and `vibewrapped card` cover the calendar year by default (in January, the
  year that just ended).
- The wrapped shows where your history really starts: when your tools' logs begin after 1 January, the date
  range on the first slide starts there and the command says so.
- `--demo` is listed again: `uvx vibewrapped --demo` shows everything on made-up data before it reads your
  history.

### Fixed

- The month chart on the wrapped used a date format Windows doesn't have.
- `scripts/pushback.py sample` never writes over a file you labelled: each sample is a new file, without the
  prompts of earlier ones. Scoring a sample weighs it back to your history, where flagged prompts are rare,
  and gives a range for recall.

## [0.4.1] - 2026-12-13

### Removed

- "Run by an AI: at least N%" is gone from `vibewrapped voice`, `voice.md` and the commit rule. Matching a
  commit to a git command an agent ran was a guess: `git log --grep=commit`, a dry run or a failed commit
  all counted. vibewrapped no longer says who wrote or ran a commit. `voice --json` loses `by_ai`,
  `unmatched` and `ai_share` under `commits`; how your commit messages read, and the share with an AI's
  Co-authored-by line, stay.

### Compatibility

What can break a script, an agent or a habit when you move from 0.4.0:

- `voice --json` no longer has `by_ai`, `unmatched` and `ai_share` under `commits`.
- `friction --json`: a theme's `count` is pushback only, so the numbers are lower than in 0.4.0, and a
  theme with no pushback is no longer listed. What you typed after stopping a turn is in `after_stopping`.
  "I pushed back on scope N times" in the profile is lower for the same reason.
- `profile --write` and `voice --write` stop with an error and write nothing when there is too little
  history, or when the file exists without an "In my own words" section. They used to write the file anyway.
- `vibewrapped wrapped` stops with an error when the period has no sessions.
- The index, `profile.md` and `voice.md` are mode 600: another account on the same computer can no longer
  read them.
- The index is rebuilt once, on the first run after upgrading.

### Fixed

- `profile --write` and `voice --write` can no longer lose what you wrote. With too little history
  they used to replace the file, notes included, with a "not enough history" stub; now the file is
  left as it is and nothing is saved where there was none. A file without the "In my own words"
  section is never overwritten. The files say what a rewrite keeps, instead of "Edit freely".
- Friction themes and the profile's "I pushed back on scope N times" counted what you typed after
  stopping a turn as pushback, sometimes twice. Themes now count pushback only; `friction --json`
  gives the rest as `after_stopping`.
- "this is not a once in a lifetime event" no longer counts as pushback: "this is not" and
  "that's not" only count when they are about the reply ("that's not what I asked").
- `vibewrapped wrapped` with no sessions in the period says so, instead of making slides of zeros.
- Two index builds at the same time no longer write to the same temporary file.

### Changed

- The index, `profile.md` and `voice.md` are readable only by you (mode 600), and the two files
  are written whole or not at all.

## [0.4.0] - 2026-12-12

### Added

- Commit messages in your voice: `vibewrapped voice` reads `git log` in the projects your sessions
  took place in, keeps the commits made with your git email (a renamed GitHub account still counts),
  and measures how they read (first-line length, how they start, capitals, full stops, prefixes,
  bodies). `voice.md` gets a rule: commit messages follow your voice, in the shape your repositories
  already use. It says how many an AI ran ("at least 57%") and never calls the rest yours. Nothing
  comes from GitHub, and nothing leaves your computer.
- `vibewrapped projects` shows your commits per project.
- A logo: the half-block wordmark from the terminal, and a pixel V icon, in `design/brand/`.

### Changed

- Every report in the app opens as a page of its own, like a real app: a title bar, a body you
  scroll with the arrow keys, space or page up and down, and a footer with the keys. ← or esc goes
  back to the menu.
- One layout for every report: the key numbers at the top, then sections with a title and short
  labelled rows. Suggestions for the next command show only in a terminal, never in piped output.
- The new identity: plain black, with sage, mist, lilac and apricot, in the terminal, the wrapped
  slides, the website and the screenshots.
- `--demo` is no longer listed: it is made-up data for tests and screenshots.
- Wrapped slides, images and videos no longer show a "1 / 7" counter.

### Fixed

- "Since last month" could say you push back more with a smaller number next to it ("more: 10 times
  this month, 14 the month before"), because it compares per prompt. When the months differ that
  much in size, it now shows the prompts too.

## [0.3.0] - 2026-12-11

### Added

- `vibewrapped voice --write`: a `voice.md` that tells any AI how you write, so what it drafts in
  your name sounds like you: your habits, what you keep correcting in AI writing, and the AI
  favourites you never use. Add `--samples FOLDER` with things you wrote yourself, and
  `--examples` for a few sentences from them. The profile points agents at it.
- Cursor and Gemini CLI: vibewrapped now reads their conversations too (Cursor's `state.vscdb`,
  Gemini CLI's `~/.gemini/tmp/*/chats`), with models, tokens, tool calls and corrections.
- A menu: `vibewrapped` on its own, in a terminal, opens one with the vibewrapped wordmark. Pick a
  report with the arrow keys, change the period with left and right, press enter to run it.
  Piped or run by an agent, it prints the overview as before (`vibewrapped stats`).
- `vibewrapped doctor`: which tools were found, how much of each is indexed, whether the profile,
  voice and agent skill are there, and what to fix.
- `vibewrapped help`: every command, grouped, and `vibewrapped help COMMAND` for every option of one.
- The profile shows what changed: the last 30 days against the 30 before ("You push back less on
  scope: 4 times this month, 8 the month before"), and `profile --json` includes it as `changes`.
- `vibewrapped --version`, `help` and the menu say who made it.

### Changed

- The website and README lead with what vibewrapped is for: teaching every AI how you work.
- A new look. The website opens on white, with near-black sections and sections in soft sage, mist,
  lilac and apricot. Screenshots and the terminal demo are a black terminal with the same soft
  colours. The wrapped slides, the share page and the plugin icon are moss: a dark green ground with
  those colours. The sparkle logo is gone for now.
- The year's wrapped opens with a soft glow behind the year, since it only comes once a year.
- The website shows the logos of the tools vibewrapped reads.
- The website and README say why vibewrapped exists, in its maker's words, and speak to anyone tired
  of re-explaining themselves to AI.
- The website has a How it works section, and its header takes the colour of the section under it.
- Screenshots and the terminal demo sit in a plain Mac terminal window, and the link previews are
  drawn sharp and centred instead of cut from the video.
- The website is simpler at the top: the command with a copy icon, then the menu running in a
  terminal. It also has a What is vibewrapped paragraph, Get started steps, questions and answers, a
  whole sample profile to read, and a link to this changelog.
- The terminal demo shows the menu: Profile, then Limits.

### Fixed

- The profile no longer says the same thing twice about short prompts.

## [0.2.0] - 2026-12-11

### Added

- Square (1:1) and wide (16:9) video: `vibewrapped wrapped --video square` or `--video wide`.
- This repository is a plugin marketplace for Claude Code and Codex, with an icon.
- A website with a playable demo at [vibewrapped.alt8.app](https://vibewrapped.alt8.app).
- `CITATION.cff`, for citing vibewrapped.

### Changed

- The version number lives in one place, `src/vibewrapped/__init__.py`.

## [0.1.0] - 2026-12-11

### Added

- The first release: the overview, `limits`, `friction`, `profile`, `card`, `wrapped`, `projects`,
  `search`, `show`, `sources`, `sql` and `skill install`, reading Claude Code, Codex, OpenCode, Ollama,
  LM Studio and JSONL.

[Unreleased]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.4.1...HEAD
[0.4.1]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/thomasisalwayslate/vibewrapped/releases/tag/v0.1.0
