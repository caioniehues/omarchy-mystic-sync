## Agent skills

### Issue tracker

GitHub Issues on `caioniehues/omarchy-mystic-sync` (remote `origin`), through the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

The five default labels: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.

### Docs and tools

Live docs: `README.md` (behaviour), `NOTES.md` (this machine), `GLOSSARY.md` (terms), `docs/nitro-glow.md` (the GPU LED chip). `docs/review*.md`, `docs/improvements.md` and `docs/fan-curve-overhaul.md` are dated records: read them for history, and keep them as written.

`scripts/check` runs every check; the pre-commit hook runs it too. `./engine.py --cc-state` prints CoolerControl's live state.
