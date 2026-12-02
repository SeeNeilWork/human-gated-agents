"""Read the local synthetic payer policies and apply the printed decision rule."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from denial_triage.models import Action, Citation, PolicyRule

_FENCE = re.compile(r"```decision-rule\n(.*?)\n```", re.DOTALL)
_HEADING = re.compile(r"(?m)^## ")


class PolicyError(ValueError):
    """A policy file is missing, unreadable, or contradicts its own rule."""


@dataclass(frozen=True)
class Section:
    payer: str
    source_file: str
    name: str
    paragraphs: tuple[str, ...]
    rule: PolicyRule


class PolicyKB:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self._files: dict[str, dict[str, Section]] = {}
        self._raw: dict[str, str] = {}
        if not directory.is_dir():
            raise PolicyError(f"Policy directory does not exist: {directory}")
        for path in sorted(directory.glob("*.md")):
            raw = path.read_text(encoding="utf-8")
            payer, sections = _parse_file(path.name, raw)
            self._files[payer] = sections
            self._raw[path.name] = raw
        if not self._files:
            raise PolicyError(f"No policy markdown files in {directory}")

    def payers(self) -> list[str]:
        return sorted(self._files)

    def raw(self, source_file: str) -> str:
        try:
            return self._raw[source_file]
        except KeyError as exc:
            raise PolicyError(f"Unknown policy file {source_file}") from exc

    def section(self, payer: str, category: str) -> Section:
        files = self._files.get(payer)
        if files is None:
            known = ", ".join(self.payers())
            raise PolicyError(f"No policy file for {payer!r}. Known payers: {known}")
        try:
            return files[category]
        except KeyError as exc:
            raise PolicyError(
                f"{payer} has no section {category!r}. Sections: {', '.join(sorted(files))}"
            ) from exc

    def cite(self, *, payer: str, category: str, notes: str) -> Citation:
        section = self.section(payer, category)
        action, quote = apply_rule(notes, section)
        return Citation(
            payer=payer,
            source_file=section.source_file,
            section=section.name,
            quote=quote,
            rule=section.rule,
            matched_action=action,
            rationale=(
                f"Matched the {section.name.replace('_', ' ')} section of "
                f"{section.source_file}. The decision rule selects {action}."
            ),
        )


def apply_rule(notes: str, section: Section) -> tuple[Action, str]:
    """Return the first matching action and the paragraph that states it.

    The default action cites the first paragraph. A signal has to appear in
    the notes and in exactly one paragraph; load time checks the second part.
    """
    lowered = notes.lower()
    for signal in section.rule.signals:
        needle = signal.contains.lower()
        if needle in lowered:
            paragraph = _paragraph_for(section, needle)
            return signal.action, paragraph
    if not section.paragraphs:
        raise PolicyError(f"{section.source_file} section {section.name} has no prose")
    return section.rule.default, section.paragraphs[0]


def _paragraph_for(section: Section, needle: str) -> str:
    matches = [paragraph for paragraph in section.paragraphs if needle in paragraph.lower()]
    if len(matches) != 1:
        raise PolicyError(
            f"{section.source_file} section {section.name} should contain "
            f"{needle!r} in exactly one paragraph, found {len(matches)}"
        )
    return matches[0]


def _parse_file(filename: str, raw: str) -> tuple[str, dict[str, Section]]:
    lines = raw.splitlines()
    title = ""
    for line in lines:
        if line.startswith("# "):
            title = line[2:].strip()
            break
    if not title:
        raise PolicyError(f"{filename} needs an H1 with the payer name")
    parts = _HEADING.split(raw)
    sections: dict[str, Section] = {}
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        name = heading.strip()
        fence = _FENCE.search(body)
        if fence is None:
            raise PolicyError(f"{filename} section {name!r} is missing a decision-rule block")
        try:
            rule = PolicyRule.model_validate(json.loads(fence.group(1)))
        except (json.JSONDecodeError, ValueError) as exc:
            raise PolicyError(f"{filename} section {name!r} has a bad decision rule") from exc
        prose = body[: fence.start()].strip()
        paragraphs = tuple(
            block.strip() for block in re.split(r"\n\s*\n", prose) if block.strip()
        )
        section = Section(
            payer=title,
            source_file=filename,
            name=name,
            paragraphs=paragraphs,
            rule=rule,
        )
        _validate_section(section)
        sections[name] = section
    if not sections:
        raise PolicyError(f"{filename} has no sections")
    return title, sections


def _validate_section(section: Section) -> None:
    if not section.paragraphs:
        raise PolicyError(f"{section.source_file} section {section.name} has no prose")
    for signal in section.rule.signals:
        needle = signal.contains.lower()
        count = sum(1 for paragraph in section.paragraphs if needle in paragraph.lower())
        if count != 1:
            raise PolicyError(
                f"{section.source_file} section {section.name}: "
                f"{signal.contains!r} appears in {count} paragraphs"
            )
        quote = _paragraph_for(section, needle)
        if signal.contains.lower() not in quote.lower():
            raise PolicyError(
                f"{section.source_file} section {section.name} quote dropped its signal"
            )
