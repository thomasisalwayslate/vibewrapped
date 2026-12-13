# Changelog

Every release of vibewrapped. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html): a fix bumps the
last number, a new feature the middle one, and a change that breaks how you use it the first.

## [Unreleased]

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
