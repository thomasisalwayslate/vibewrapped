# Changelog

Every release of vibewrapped. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html): a fix bumps the
last number, a new feature the middle one, and a change that breaks how you use it the first.

## [Unreleased]

### Added

- `vibewrapped voice --write`: a `voice.md` that tells any AI how you write, so what it drafts in
  your name sounds like you: your habits, what you keep correcting in AI writing, and the AI
  favourites you never use. Add `--samples FOLDER` with things you wrote yourself, and
  `--examples` for a few sentences from them. The profile points agents at it.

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

[Unreleased]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/thomasisalwayslate/vibewrapped/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/thomasisalwayslate/vibewrapped/releases/tag/v0.1.0
