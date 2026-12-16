"""Stage 6 API differences and version-step planning."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

from plugins_rescuer.scan import CATEGORIES, Finding
from plugins_rescuer.versioning import parse_version

_REQUIRED_ENTRY_FIELDS = frozenset(
    {"id", "from", "to", "categories", "symbols", "summary", "replacement", "source"}
)
_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


@dataclass(frozen=True)
class ApiDifference:
    id: str
    from_version: str
    to_version: str
    categories: tuple[str, ...]
    symbols: tuple[str, ...]
    summary: str
    replacement: str
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "from": self.from_version,
            "to": self.to_version,
            "categories": list(self.categories),
            "symbols": list(self.symbols),
            "summary": self.summary,
            "replacement": self.replacement,
            "source": self.source,
        }

    def overlaps(self, source_version: str, target_version: str) -> bool:
        start = parse_version(self.from_version).key
        end = parse_version(self.to_version).key
        source = parse_version(source_version).key
        target = parse_version(target_version).key
        return start <= target and end >= source

    def matches_finding(self, finding: Finding) -> bool:
        if finding.category not in self.categories:
            return False
        return any(_symbol_matches(pattern, finding.symbol) for pattern in self.symbols)


@dataclass(frozen=True)
class ApiDiffResult:
    findings_before: tuple[dict[str, Any], ...]
    findings_after: tuple[dict[str, Any], ...]
    version_steps: tuple[dict[str, Any], ...]
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "findings_before": list(self.findings_before),
            "findings_after": list(self.findings_after),
            "version_steps": list(self.version_steps),
            "notes": list(self.notes),
            "source_modified": False,
        }


def _symbol_matches(pattern: str, symbol: str) -> bool:
    if symbol == pattern:
        return True
    if pattern.endswith(".*"):
        return symbol.startswith(pattern[:-1])
    return symbol.startswith(f"{pattern}.") or symbol.startswith(pattern)


@lru_cache(maxsize=1)
def load_api_differences() -> tuple[ApiDifference, ...]:
    data_path = resources.files("plugins_rescuer.data").joinpath("api_differences.json")
    with data_path.open("r", encoding="utf-8") as fh:
        raw = json.load(fh)
    return validate_api_differences(raw)


def validate_api_differences(raw: Any) -> tuple[ApiDifference, ...]:
    if not isinstance(raw, dict):
        raise ValueError("API differences data must be a JSON mapping.")
    if raw.get("schema_version") != 1:
        raise ValueError("API differences data must use schema_version 1.")
    entries = raw.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("API differences data must contain a non-empty 'entries' list.")
    validated: list[ApiDifference] = []
    seen: set[str] = set()
    for index, item in enumerate(entries):
        label = f"entry {index}"
        if not isinstance(item, dict):
            raise ValueError(f"API differences {label} must be a mapping.")
        missing = _REQUIRED_ENTRY_FIELDS - set(item)
        unknown = set(item) - _REQUIRED_ENTRY_FIELDS
        if missing:
            raise ValueError(f"API differences {label} missing fields: {sorted(missing)}.")
        if unknown:
            raise ValueError(f"API differences {label} unknown fields: {sorted(unknown)}.")
        entry_id = item["id"]
        if not isinstance(entry_id, str) or not _ID_RE.fullmatch(entry_id):
            raise ValueError(f"API differences {label} has an invalid id.")
        if entry_id in seen:
            raise ValueError(f"API differences id {entry_id!r} is duplicated.")
        seen.add(entry_id)
        for key in ("from", "to", "summary", "replacement", "source"):
            if not isinstance(item[key], str) or not item[key].strip():
                raise ValueError(
                    f"API differences {entry_id!r}: {key!r} must be a non-empty string."
                )
        parse_version(item["from"])
        parse_version(item["to"])
        for field in ("categories", "symbols"):
            values = item[field]
            if not isinstance(values, list) or not values:
                raise ValueError(
                    f"API differences {entry_id!r}: {field!r} must be a non-empty list."
                )
            if any(not isinstance(value, str) or not value.strip() for value in values):
                raise ValueError(
                    f"API differences {entry_id!r}: {field!r} must contain non-empty strings."
                )
        bad_categories = [value for value in item["categories"] if value not in CATEGORIES]
        if bad_categories:
            raise ValueError(
                f"API differences {entry_id!r}: unknown categories {sorted(bad_categories)}."
            )
        validated.append(
            ApiDifference(
                id=entry_id,
                from_version=item["from"].strip(),
                to_version=item["to"].strip(),
                categories=tuple(item["categories"]),
                symbols=tuple(item["symbols"]),
                summary=item["summary"].strip(),
                replacement=item["replacement"].strip(),
                source=item["source"].strip(),
            )
        )
    return tuple(validated)


def plan_version_steps(source_version: str, target_version: str) -> tuple[str, ...]:
    from plugins_rescuer.versioning import get_version_entry, load_version_data

    source = parse_version(source_version)
    target = parse_version(target_version)
    entries = sorted(
        (entry for entry in load_version_data()["versions"] if entry.get("paper_api")),
        key=lambda entry: entry["order"],
    )
    source_entry = get_version_entry(source_version)
    if source_entry is None:
        raise ValueError(f"Source version {source_version!r} is not in the version data.")
    steps = [source_entry["version"]]
    for entry in entries:
        version = parse_version(entry["version"])
        if source.key < version.key <= target.key:
            steps.append(entry["version"])
    if steps[-1] != target_version and str(target) != steps[-1]:
        raise ValueError(f"Target version {target_version!r} is not in the version step plan.")
    return tuple(steps)


def _coverage_for_step(
    step_from: str,
    step_to: str,
    differences: tuple[ApiDifference, ...],
) -> str:
    for difference in differences:
        if difference.from_version == step_from and difference.to_version == step_to:
            return "tested"
    for difference in differences:
        if difference.overlaps(step_from, step_to):
            return "partly tested"
    return "untested"


def build_version_steps(source_version: str, target_version: str) -> tuple[dict[str, Any], ...]:
    steps = plan_version_steps(source_version, target_version)
    differences = load_api_differences()
    return tuple(
        {
            "from": start,
            "to": end,
            "coverage": _coverage_for_step(start, end, differences),
        }
        for start, end in zip(steps, steps[1:], strict=False)
    )


def api_differences_for_finding(
    finding: Finding,
    source_version: str,
    target_version: str,
    differences: tuple[ApiDifference, ...] | None = None,
) -> tuple[ApiDifference, ...]:
    items = differences if differences is not None else load_api_differences()
    return tuple(
        item
        for item in items
        if item.overlaps(source_version, target_version) and item.matches_finding(finding)
    )


def _annotate_findings(
    findings: tuple[Finding, ...],
    source_version: str,
    target_version: str,
    differences: tuple[ApiDifference, ...],
) -> tuple[dict[str, Any], ...]:
    result: list[dict[str, Any]] = []
    for finding in findings:
        payload = finding.to_dict()
        payload["api_differences"] = [
            item.to_dict()
            for item in api_differences_for_finding(
                finding, source_version, target_version, differences
            )
        ]
        result.append(payload)
    return tuple(result)


def analyze_api_differences(
    findings_before: tuple[Finding, ...],
    findings_after: tuple[Finding, ...],
    source_version: str,
    target_version: str,
) -> ApiDiffResult:
    differences = load_api_differences()
    before = _annotate_findings(findings_before, source_version, target_version, differences)
    after = _annotate_findings(findings_after, source_version, target_version, differences)
    steps = build_version_steps(source_version, target_version)
    notes = (
        f"Planned {len(steps)} Paper API step(s) from {source_version} to {target_version}.",
        f"Attached API notes to {sum(bool(item['api_differences']) for item in after)} finding(s).",
        "API difference stage did not modify the work copy.",
    )
    return ApiDiffResult(
        findings_before=before,
        findings_after=after,
        version_steps=steps,
        notes=notes,
    )
