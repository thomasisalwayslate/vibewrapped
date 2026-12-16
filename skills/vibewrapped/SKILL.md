---
name: vibewrapped
description: Make a Wrapped recap, slide deck, terminal card or video of the user's AI coding activity when they ask for one.
---

# VibeWrapped

Run the CLI only for a requested recap. If the person is exploring, use fictional data.
Keep --demo on every step of a trial.

- Preview a fictional story with `uvx vibewrapped wrapped --demo --no-open`.
- Build the requested story with `uvx vibewrapped wrapped --no-open`.
- For a terminal card use `uvx vibewrapped card --style receipt`. Other styles are character, tiles, heatmap, compact and wrapped.
- Use --year YYYY, --month, --week, --today, --days N or --all for the period.
- Add --png, --gif, or --video story, --video square or --video wide for requested exports.

Return the local output path. Keep the recap private unless the person explicitly approves
sharing the exact material. Do not upload files, read raw logs or request extra data to fill gaps.
If the user wants everything to stay local, give them the command to run themselves.
Report hours as estimates and archetypes as playful labels.
