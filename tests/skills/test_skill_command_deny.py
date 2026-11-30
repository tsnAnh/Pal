import re
from pathlib import Path

from agent.skill_commands import SKILL_COMMAND_DENY
from agent.skill_utils import parse_frontmatter

REPO = Path(__file__).resolve().parents[2]

SETTINGS = re.compile(
    r"\bhermes\s+(config\s+(set|unset)|mcp\s+(add|install|remove|configure)|profile\s+(create|delete)"
    r"|plugins\s+(install|enable|disable|remove)|tools\s+(enable|disable)|cron\s+(add|remove))"
    r"|\bskill_manage\(|\b(mcporter\s+config|claude\s+mcp)\s+(add|remove)|\bsave-(twilio|bland|vapi)\b"
)
DELETE = re.compile(
    r"(?i)(?<![\w.-])(delete|remove|rm|prune|destroy|terminate)(?!\w)|\.delete\(|delete(Block|Doc)|removeDoc"
)
FENCE = re.compile(r"^\s*(```|~~~)")
INLINE_CODE = re.compile(r"`([^`\n]+)`")

OWN_FILES = "removes only its own temp, build or state files"
PROSE = "the word appears in code or prose; deletes nothing of the user's"
EXEMPT = {
    **dict.fromkeys(("ascii-video", "code-wiki", "codex", "grok", "excel-author", "microsoft-office", "pdf",
                     "pptx-author", "watchers"), OWN_FILES),
    "research-paper-writing": "own build files and optional tool setup",
    **dict.fromkeys(("ast-grep", "shop"), "tool uninstall or upgrade notes"),
    "youtube-content": "optional one-time setup the owner does",
    "jupyter-notebook": "edits inside a document the user asked to edit",
    **dict.fromkeys(("anatomy", "auteur", "axolotl", "computer-use", "dspy", "ip-as-logo", "p5js",
                     "pytorch-lightning", "qmd", "segment-anything-model", "simple-english", "unsloth"), PROSE),
    **dict.fromkeys(("rest-graphql-debug", "scrapling"), "HTTP verb examples"),
}


def _code_snippets(markdown: str):
    fenced = False
    for line in markdown.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        elif not line.lstrip().startswith(("#", "//")):
            yield from [line] if fenced else INLINE_CODE.findall(line)


def _repo_skills() -> dict[str, list[Path]]:
    skills: dict[str, list[Path]] = {}
    for root in ("skills", "optional-skills"):
        for skill_md in sorted((REPO / root).rglob("SKILL.md")):
            frontmatter, _ = parse_frontmatter(skill_md.read_text(encoding="utf-8-sig"))
            skills.setdefault(str(frontmatter["name"]), []).extend(skill_md.parent.rglob("*.md"))
    return skills


def _changes_settings_or_deletes(files: list[Path]) -> bool:
    return any(
        SETTINGS.search(snippet) or DELETE.search(snippet)
        for path in files
        for snippet in _code_snippets(path.read_text(encoding="utf-8-sig"))
    )


def test_every_repo_skill_with_a_settings_or_delete_command_is_decided():
    flagged = {name for name, files in _repo_skills().items() if _changes_settings_or_deletes(files)}
    assert flagged, "the detector found nothing, so it cannot guard anything"
    undecided = sorted(flagged - SKILL_COMMAND_DENY - EXEMPT.keys())
    assert not undecided, f"add to SKILL_COMMAND_DENY or to the reviewed exemptions: {undecided}"


def test_every_denied_name_is_a_repo_skill():
    assert not sorted(SKILL_COMMAND_DENY - _repo_skills().keys())
