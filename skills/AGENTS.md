# skills/ + optional-skills/ — bundled skills, authoring standards, curator

Applies on top of the root `AGENTS.md`.

Reviewing a skill PR: check the target directory — heavy-dep or niche skills go to `optional-skills/`.

## Authoring standards

`tests/skills/test_authoring_standards.py` blocks: required frontmatter fields, `name` = directory, `description` ≤ 60 chars / one sentence / period / marketing words, resolving `related_skills`, no machine-local paths, size limit, paste-safe shell snippets. Everything below is advisory (review judgment):

- **`description`:** state the capability, not the implementation; no "advanced"; don't repeat the name or the category name.
- **`author` credits the human first.** External contributor's real name + GitHub handle first,
  "Hermes Agent" second. A commit authored as "Hermes Agent" (they drafted with Hermes) is replaced
  with the human's name — credit the human, not the tool.
- **Modern section order:** `# <Skill> Skill`, 2–3 sentence intro (what it does and doesn't),
  `## When to Use`, `## Prerequisites`, `## How to Run`, `## Quick Reference`, `## Procedure`,
  `## Pitfalls`, `## Verification`. ~200 lines for a complex skill, ~100 simple. Cut intro fluff,
  marketing prose, and env-var re-explanations already in Prerequisites.
- **`scripts/`, `references/`, `templates/`.** Don't make the model inline-write parsers or
  non-trivial logic every call — ship a helper script and reference it by skill-relative path.
- **Tests at `tests/skills/test_<skill>_skill.py`**, stdlib + pytest + `unittest.mock` only, no
  live network. Run `scripts/run_tests.sh tests/skills/test_<skill>_skill.py -q`.
- **`.env.example` additions sit in a clearly delimited block.** Contributor copies of the file are
  usually stale; edits outside the skill's own block are dropped during salvage.

## Curator (skill lifecycle)

Invariants: touches only `created_by: "agent"` skills (bundled + hub-installed are off-limits;
`prune_builtins` lets the deterministic inactivity walk archive bundled skills but never adds them
to the LLM pass's candidate list, and neither are `skills.disabled` names, which `skill_view`
refuses — the fork must only be offered skills it can read and write);
never deletes — archive is the maximum; pinned skills are exempt from every auto-transition and
the LLM review; `skill_manage(action="delete")` refuses pinned skills while patch/edit/write_file/
remove_file still work so the agent can keep improving them.
