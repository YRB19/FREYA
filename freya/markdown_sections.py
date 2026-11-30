"""Conservative boundaries for Obsidian level-two heading patches.

Keep original offsets: verification must not re-render or normalize unrelated
Markdown. Ignore fenced code and YAML frontmatter, and reject ambiguous targets.
"""
import re
from dataclasses import dataclass


class SectionError(ValueError):
    pass


@dataclass(frozen=True)
class SectionParts:
    prefix: str  # includes the target heading and its original line ending
    body: str
    suffix: str


def section_parts(text: str, target: str) -> SectionParts:
    if not isinstance(target, str) or not target.strip():
        raise SectionError("no section specified")
    headings = []
    offset = 0
    fence = None
    frontmatter = False
    for index, line in enumerate(text.splitlines(keepends=True)):
        raw = line.rstrip("\r\n")
        if index == 0 and raw == "---":
            frontmatter = True
        elif frontmatter:
            if raw in {"---", "..."}:
                frontmatter = False
        elif fence:
            if re.fullmatch(r" {0,3}" + re.escape(fence[0]) + "{" + str(fence[1]) + r",}[ \t]*", raw):
                fence = None
        else:
            opening = re.match(r"^ {0,3}(`{3,}|~{3,})(.*)$", raw)
            if opening and not (opening[1][0] == "`" and "`" in opening[2]):
                fence = (opening[1][0], len(opening[1]))
            else:
                heading = re.match(r"^ {0,3}(#{1,6})(?:[ \t]+(.*)|[ \t]*)$", raw)
                if heading:
                    name = re.sub(r"[ \t]+#+[ \t]*$", "", heading[2] or "").strip()
                    headings.append((name, len(heading[1]), offset, offset + len(line)))
        offset += len(line)
    matches = [h for h in headings if h[0] == target]
    if len(matches) != 1:
        raise SectionError("section is missing or ambiguous")
    _, level, start, body_start = matches[0]
    if level != 2:
        raise SectionError("only level-two section targets are supported")
    end = next((h[2] for h in headings if h[2] > start and h[1] <= level), len(text))
    return SectionParts(text[:body_start], text[body_start:end], text[end:])
