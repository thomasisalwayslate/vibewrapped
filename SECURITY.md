# Security and privacy

vibewrapped reads private conversation logs, so privacy bugs count as security bugs: anything that
writes to a source log, sends data off the machine, or shows a project name or prompt text on a
shareable card, slide, video or caption.

Report these privately through
[GitHub's advisory form](https://github.com/thomasisalwayslate/vibewrapped/security/advisories/new),
not in a public issue. I'll reply within a week.

The only network activity by design: `wrapped --video` serves the story page on `127.0.0.1` for the
seconds it takes to record, the Share buttons on that page open the sites you click, and
`voice --github` asks GitHub for your own commits through the `gh` command, only when you pass it.
