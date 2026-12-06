# STYLE.md

## Entries

### S1. Comments keep the why, never the what

- Why: AGENTS.md "Rules that apply everywhere" requires it, and no tool enforces it.
- Bad: `# loop over the sessions`
- Good: `# Compression rewrites past context, so the cached prefix is invalid after this point.`
- Promotion: style-only
- Source: AGENTS.md

### S2. A moved symbol takes its docs with it

- Why: internal moves leave no re-export shim, so stale paths in docs and skills mislead agents.
- Bad: moving `foo` to a sibling module and leaving `website/docs` pointing at the old path.
- Good: grep `website/docs`, `skills/` and every `AGENTS.md` for the old path in the same change.
- Promotion: review
- Source: AGENTS.md "Packages and Python shape"
