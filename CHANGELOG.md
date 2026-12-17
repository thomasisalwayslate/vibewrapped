# Changelog

Every release of vibewrapped. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html): a fix bumps the
last number, a new feature the middle one, and a change that breaks how you use it the first.

## [Unreleased]

## [0.8.2] - 2026-12-17

### Added

- The story video ends on a closing frame: the vibewrapped mark, the command to make your own, the website and
  who made it.

### Fixed

- `--video` no longer fails now and then while removing the browser's temporary profile.

## [0.8.1] - 2026-12-16

### Added

- `--gif` also saves the story as a GIF, for a README or a chat that plays no video (needs ffmpeg).
- The page's video export lets you pick 60 or 30 fps next to story, square or wide.

### Changed

- "Save video" on the page draws every frame and encodes an H.264 MP4 in the browser, so it keeps its frame
  rate. It used to record the story in real time: frames dropped when the computer was busy, and Firefox saved
  a slowed-down WebM. Browsers that cannot encode H.264 still record in real time.
- `--video` uses the same encoder and no longer needs ffmpeg. It is about twice as fast.

### Fixed

- The share card names tools properly ("Claude Code", not "claude-code"), and a one-line moment no longer sits
  in a half-empty box.
- The example slides in the README and on the website are PNGs: Firefox could draw the big words of an SVG slide
  with the wrong letters.

## [0.8.0] - 2026-12-16

### Added

- Two new slides: the languages you built in, counted from the files your agents created or edited, and the
  AI's side: its replies and words, its tool calls and how many failed, its most-run commands, your top
  models, and how often it told you you were right.
- Reads eight more tools: Hermes Agent, Goose, Qwen Code, Kimi Code (and the older kimi-cli), GitHub Copilot
  CLI, GitHub Copilot Chat in VS Code, Cline and Roo Code.

### Changed

- The story video is drawn frame by frame at 60 fps when ffmpeg is installed, and the page plays at the
  screen's own rate.
- The README's GIF plays at 30 fps, larger and sharper.

## [0.7.0] - 2026-12-16

### Changed

- Running vibewrapped opens your recap. The explicit wrapped and card commands still work.
- The recap uses an in-memory database and reads the available source logs. Earlier exclusions
  and forgotten conversations still apply. Existing indexes and kept copies are left alone.

### Removed

- The interactive history browser, search, archive management, profiles, HUMAN.md editor and
  general reports have moved out of this package. If you rely on those commands, keep using
  the 0.6.0 release during the transition.

## [0.6.0] - 2026-12-15

### Changed

- Wrapped is redrawn in vibewrapped's own colours, the same as the app and the website: black, blue for what
  you read and orange for the moments that needed you. The slides carry the website's wordmark, and the
  terminal cards use the terminal's blue.
- Wrapped tells only what happened, in up to eight slides: a ring of every day you showed up, coloured by
  the tool that led it; your hours; your tools, with the days you went to another tool and back; the limits
  you hit (only if you hit one); how your prompts changed month by month; the shortest prompt that started
  your longest run of tool calls (only if one did); your archetype; and a tighter share card with the ring,
  three numbers and one thing that happened.
- Archetypes are earned by one measured rule each and carry a plain ASCII mark: The Boomerang `<`, The
  Conductor `|||`, The Night Shift `)`, The Early Bird `^`, The One-Worder `>_`, The Novelist `==`, The
  Marathoner `~`, The Back-seat Driver `!`, or The All-Rounder `+` when no habit stands out.

### Fixed

- Prompts are counted once. A Codex history migration that wrote old messages out again in one go, and
  Claude Code conversations forked from another (they start with a copy of it), were counted as new
  prompts; they are now marked (`messages.copied` is `replay` or `fork`) and left out of prompts, time
  and pushback. Slash commands such as `/model` are no longer counted as prompts (`messages.kind` is
  `command`), and their arguments are kept. Your index is rebuilt once to apply this.
- Wrapped, the cards and the overview show hours as an estimate (≈), as they come from the gaps between
  your prompts.

## [0.5.0] - 2026-12-15

vibewrapped now does one thing first: it finds what you and your AI tools said and shows it where it was
said. It measures and counts; it no longer suggests rules or says what a number means about you. What to
make of your history is for you, or for the agent you ask.

### Added

- More of what you said is in the index. In Claude Code, messages you typed while the AI was still working
  and the answers you picked on question cards were not indexed; now they are (`messages.kind` is `queued`
  or `answer`). Messages are kept whole: they used to be cut at 20,000 characters. `messages.pasted` says how
  much of a message is pasted material. Your index is rebuilt once to apply this.
- Every message has a reference that stays the same (`m3fa92c01bd`): search, friction, voice and the app
  give it, and `vibewrapped show SESSION REF` opens that message. It is built on the tool's own id for the
  message where there is one, otherwise on when it was said and by whom (`messages.ref`, `ref_from`,
  `source_id`). Rebuilding the index, or reading more of a log than before, does not change it. A reference
  that matches no message is answered with that, never with another message. A position (`show SESSION 12`)
  still works, and can shift between rebuilds.
- `messages.author_from` says how it is known who wrote a message: `source` (the log says so) or `inferred`
  (a rule on its wording decided). Search hits carry it.
- `vibewrapped show` says what the tools did after each message, on one line (`then: npm test (failed) · +2
  more`): the calls, never what they printed. In `show --json` these are `tool_calls`, each with the message
  it follows (`after_ref`); in the index, `tool_calls.after_seq`.
- `vibewrapped show` ends with the command that continues a conversation in the tool it came from
  (`cd FOLDER && claude --resume ID`, `codex resume ID`, `opencode --session ID`), and `r` copies it in the
  app. vibewrapped never runs it. It is said only when the tool still has that conversation at that moment:
  not for a kept copy, an archived Codex session, a session an agent ran, a folder that is gone, or a
  Claude Code conversation of which only your prompts are left in `history.jsonl` (`show` now says that
  instead of calling the file a transcript). Ids and folders are checked and quoted before they go into
  the line. `show --json` has it as `resume` (`available`, `command`, `cwd`, `argv`, or `why`). Tools whose
  command was not verified get none.
- The index records what each build found: per tool, whether its logs were read, are not there, could not
  be read or are turned off (`sources`), and each log that is there and could not be read (`unread`). One
  log that cannot be read no longer stops the build; `vibewrapped index` says how many were skipped.
- `vibewrapped keep`: conversations can outlive their logs. It is off unless you turn it on. With
  `vibewrapped keep on`, every conversation is copied to `~/.local/share/vibewrapped/kept` while its tool
  still has it: one private file each. When the tool later deletes its log, the conversation stays
  searchable and is marked as a kept copy (`sessions.kept`, and `kept` on search hits). A tool that is turned
  off, not found or unreadable is not taken for a deleted conversation. A kept copy is never replaced by a
  shorter one. `keep off` stops copying and deletes nothing; `keep clear` deletes the copies after saying
  what goes.
- `vibewrapped forget SESSION` (or `--project NAME`) removes a conversation for good: from the index, search,
  reports and the kept copies, with the sessions agents ran for it. It is not read again while its log is
  still there; only a keyed fingerprint is held to recognise it. It shows what goes and asks first
  (`--dry-run` only shows; `--undo ID` takes one back). It never touches a tool's own log, and it says which
  files are left.
- `vibewrapped exclude PROJECT` leaves a project out of the index and the kept copies; `--remove` reads it
  again.
- `forget`, `exclude` and `keep clear` read your tools before they ask, whatever `--no-refresh` says, so
  what they tell you is true at that moment: how many conversations exist only as a kept copy, and for how
  many it cannot be told because a log was not found or could not be read. If a log disappears while the
  question is on screen, nothing is deleted and you are asked to run the command again.
- Only one vibewrapped at a time changes your history. An index build, `keep`, `forget` and `exclude` wait
  for each other, and each decision is added to what is decided at that moment. Two commands in two
  terminals cannot undo each other, and a build that began before a `forget` cannot bring it back.
  An `exclude` that was cut short is finished by the next build, like a `forget`.
- A project's name is its folder's whole name: `My Project`, `it's a garden` and `Café Crème` were cut at the
  space or quote (`My`, `it`). In the text of a command, a quoted path or an escaped space is read whole too.
- The archetype stays in the Wrapped and its cards, and says so: the Wrapped page, `story.json`
  (`archetype.note`) and the help of `wrapped` and `card` call it what it is, a name for fun made from when
  you work and how you prompt. Nothing that measures, advises or writes HUMAN.md reads it.
- `vibewrapped doctor` shows what your history rests on: per tool how far back it goes, how many
  conversations are here only as a kept copy, and how many logs could not be read; whether keeping is on, how
  much is kept and where; what is forgotten or left out. Where it says that a tool deletes its logs after a
  number of days, it also names `vibewrapped keep on` and what that means: a copy stays here after you delete
  the conversation in the tool. Keeping stays off unless you turn it on. `doctor --json` has the same as `history`, `unread`
  and per-tool `first`, `state`, `unread`, `only_copy`, `not_found`.
- `vibewrapped search` with no words lists your most recent conversations.
- `vibewrapped search` takes `--project`, `--source` and a period (`--week`, `--month`, `--year 2025`,
  `--days N`); before, these were accepted and ignored. A project can be named by part of its name, and one
  that does not exist is answered with the names that do. Each hit says whether the words were in something
  you pasted (`in_pasted`), typed while the AI worked or picked on a card (`kind`). Punctuation that used to
  be a search-syntax error is now searched as plain words.
- `vibewrapped show` takes the first characters of a session id, `--before N`, `--after N` and `--full`
  (every message whole), marks the message you asked for, and labels pasted text and card answers.
- In the app, Search is the main screen. It opens on your recent conversations; `/` searches; `f`, `p` and
  `t` filter by who said it, project and period; enter opens a result in its conversation, `[` and `]` read
  further back and on; `c` copies the message with the line that leads back to it
  (`vibewrapped show ID REF  # date · tool · project · “title”`).
- `vibewrapped friction` shows where the latest correction of each theme was said, with the command that
  opens it. In `friction --json` each theme has `quotes`: the text, `session_id`, `ref`, date, tool, project.
- `vibewrapped voice` shows what you asked AIs to change in their writing: how often, and where you last
  said it. In `voice --json`, each item of `feedback` has `label`, `count` and `quotes`.
- `vibewrapped human`: your HUMAN.md, one plain Markdown file in which you say how an AI should work with
  you. Every line is one you wrote: `--add "TEXT" --section NAME` shows the change and saves it when you say
  yes (`--dry-run` only shows it). In the app, `a` adds a line, `u` takes the last one back and `w` saves. The
  file is yours: no markers, no statistics, nothing that needs vibewrapped. It lives in
  `~/.config/human/HUMAN.md` (or `$HUMAN_MD`, or `[human] path` in the config). `--show` prints it, `--path`
  says where it is, `--connect` shows how each tool reads it and which steps are manual, `--export` copies it.
- What you wrote under "In my own words" in an older `profile.md` is carried into your first HUMAN.md, word
  for word, as part of the preview. `profile.md` is never changed or deleted.
- Objects from `--json` carry `schema_version` (2).
- A wrapped to look at before installing anything: vibewrapped.alt8.app/wrapped/example is the page
  `vibewrapped wrapped` builds, from made-up data, and it says so. `wrapped --demo` builds the same page.
- Started with `uvx` and not installed, every next step, the help, the checks and the errors say
  `uvx vibewrapped …`, the command that works for you; `vibewrapped help` then ends with how to install it.

### Changed

- The start screen, `vibewrapped help`, the package and the plugin say what it is for first: find what you
  said to AI, and pick up where you left off.
- The plugin icon and the logo match the website: black and white, with the blue › the app prints.
- `vibewrapped search` looks through all your history unless you name a period. It used to stop at the last
  365 days.
- The skill follows the same rule as the tool: it searches, reads around a hit and cites where it found
  something. It interprets when you ask it to, and writes to your HUMAN.md only the line you approved.
- The app is one screen of panes: the list on the left (Search, then how you work, then your activity), what
  you chose beside it, and the keys that work on the last line. Moving through the list shows each screen at
  once; enter or tab goes into the pane to scroll it, and esc comes back. It opens on a start screen with the
  logo, how much it has read, and the screens people open most. The overview is drawn for the app: the
  numbers, the year as a grid, your tools beside the hours of your day, and your limits. Resizing the window
  redraws at once (macOS and Linux). In a window smaller than 80 × 24 the app says so and waits for a larger
  one.
- A new look in the terminal: orange and blue, on your terminal's own background. Orange (#FF5C38) is where
  you are and what needs you: the row you are on (black text on orange), a limit nearly reached, the words a
  search matched. Blue is what you read: the activity grid, the bars, the hours of your day, headings, and
  the lines about to be saved to your HUMAN.md. The four pastels are gone from the app and the reports;
  Wrapped's cards and slides keep their own colours. A terminal with a light background that says so
  (`COLORFGBG`) gets the blues the other way round.
- Once you have a HUMAN.md, `profile --write` no longer rewrites `profile.md`, so there is one place for
  instructions. `profile --write PATH` still saves the report.
- The website's front page is short and black and white, with one scale of blue: the line, the command, the
  app running from its start screen, what is inside, HUMAN.md, Wrapped and five questions. Wrapped's page
  keeps its own colours.
- The website has three more pages. HUMAN.md: what the file is, how a line gets in, how each tool reads it, and
  what is and isn't known about whether such a file helps, with the studies linked. Docs: every command, the
  supported tools, how the numbers work and privacy. About: why it exists and what it holds to.
- `human --connect` says what a tool that runs in the cloud does with the file.
- The time after a usage limit is no longer called waiting. The gap until your next prompt can hold a night's
  sleep or other work, so `limits`, the cards and the Wrapped slide now say "typically back after" with the
  median gap, and the total of "hours waiting" is gone. In `limits --json` and the wrapped story,
  `median_wait_minutes` is now `median_minutes_until_next_prompt` and `blocked_hours` is removed.
- The Wrapped slide about how you prompt states what was counted and no longer says what it means about you.
- Corrections about how something reads (too formal, emoji, exclamation marks) count as wording, where some
  were counted as scope.
- Nothing made to be shared shows pushback any more: not the cards, the slides, the share text or
  `card --json` (which now has `turns_stopped` in place of `pushback_rate`). Pushback is matched on keywords
  and has not been checked against labelled examples yet, so it stays in `vibewrapped friction`. Turns you
  stopped, which the tools log as events, are shown instead.
- The signature move on the character card and the archetype slide is a measured habit with its number
  ("Session hopping · 26% of prompts switch session"), where it used to be your most used verb.
- Cards and slides link to vibewrapped.alt8.app. A story made with `--demo` is saved apart from your own.
- Pushback detection looks for words aimed at the reply ("you forgot", "that's not what", "undo that", an
  opening "no,") where it used to match a word anywhere, so "add a stop button", "never log passwords" and
  "implement undo" no longer count, and text in quotes is ignored. On labelled made-up prompts written after
  the change, 71% of what it flags is pushback (was 47%) and it finds 60% of it (was 35%):
  `tests/pushback.tsv`, scored by `uv run scripts/pushback.py`. The pushback numbers in `friction` will change.
- `--year` is now a calendar year: this year so far, or the one you name (`--year 2025`). It used to mean the
  last 365 days while the wrapped slides called that "2026". `--days 365` still gives the rolling year, named
  "365 days". `vibewrapped wrapped` and `vibewrapped card` cover the calendar year by default (in January, the
  year that just ended).
- The wrapped shows where your history really starts: when your tools' logs begin after 1 January, the date
  range on the first slide starts there and the command says so.
- `--demo` is listed again: `uvx vibewrapped --demo` shows everything on made-up data before it reads your
  history. Its history now holds the made-up database decision the website shows, so
  `vibewrapped --demo search sqlite postgres` finds it. Every command the demo suggests next keeps `--demo`, also
  through uvx, so following one never reads or indexes your real history.

### Removed

These told you, or your AI, what to do. The counts behind them are still there; the conclusions are yours.
Nothing you wrote is touched: an existing `HUMAN.md`, `profile.md` or `voice.md` stays as it is until you
run a `--write` again.

- `vibewrapped profile` no longer ends with "How an AI could adapt to you", and a `profile.md` written from
  now on has no "Adapt to me" section. **In `profile --json`, `adaptations` and `questions` are gone**; it
  holds `signals` and `changes` (the last 30 days against the 30 before, as before).
- `vibewrapped voice` no longer writes do/don't rules, and no longer measures commit messages: it is about
  your own writing and what you asked to be changed. **In `voice --json`, `rules` and `commits` are gone,
  and `feedback` items have `label` where they had `short` and `rule`.** The next `voice --write` puts
  "What I asked AIs to change" where "Do and don't" was and drops "Commit messages"; "In my own words" is
  kept. The measurements, the words you never use and the samples stay. `vibewrapped projects` still counts
  your commits per project.
- **In `friction --json`, `rule_candidates` is gone.** Themes, counts and examples stay, with `quotes` added.
- `vibewrapped limits` ends with what the numbers say, where it gave advice.
- The archetype slide of the Wrapped no longer lists suggestions for your AI, and the character card no
  longer ends with lines on how to work with you.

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

[Unreleased]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.8.2...HEAD
[0.8.2]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.8.1...v0.8.2
[0.8.1]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.8.0...v0.8.1
[0.8.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/thomasisalwayslate/vibewrapped/releases/tag/v0.1.0
