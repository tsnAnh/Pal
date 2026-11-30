import re
from enum import Enum


class AttachmentProblem(Enum):
    SCOPE_MISSING = (
        "I can't open {name}: this Slack app is missing the files:read permission, so its owner needs to add it "
        "and reinstall the app.")
    TOO_LARGE = "I can't open {name}: it is larger than the {limit} limit."
    DOWNLOAD_FAILED = "I couldn't download {name}. Please share it again."
    NO_ACCESS = "I can't open {name}: this app isn't allowed to read it."
    GONE = "I can't open {name}: it is no longer available."
    UNREADABLE = "I saved {name} but couldn't read what's inside it."


class AttachmentRejected(Exception):
    def __init__(self, problem: AttachmentProblem, limit_bytes: int = 0) -> None:
        super().__init__(problem.name)
        self.problem = problem
        self.limit_bytes = limit_bytes


def attachment_notice(name: object, problem: AttachmentProblem, limit_bytes: int = 0) -> str:
    safe = re.sub(r"[^\w.\- ]", "_", str(name or "")).strip()[:120]
    return problem.value.format(name=safe or "the file", limit=f"{limit_bytes // (1024 * 1024)} MB")


def notices_block(notices: list[str]) -> str:
    lines = list(dict.fromkeys(notices))
    if not lines:
        return ""
    return "\n".join([
        "[A file the user shared could not be read. Tell the user this in one plain line, and do not guess at "
        "its contents:", *lines]) + "]"
