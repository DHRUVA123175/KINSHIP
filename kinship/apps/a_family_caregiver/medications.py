"""Medication list reading, dose parsing, and the deterministic medication-safety checks.

Spec: .kiro/specs/app-a-family-caregiver/requirements.md, section 2. Properties:
.kiro/pbt/med-safety-properties.py (M1 to M6). All thresholds come from the reviewed knowledge
base (``drug_interactions.yaml``, ``dose_ranges.yaml``); nothing clinical is hard-coded here.

The checks never recommend starting, stopping, or changing a medication. A finding is a question
for the prescriber or pharmacist.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Literal, cast

from kinship.skeleton.knowledge.matching import contains_phrase, normalize_text
from kinship.skeleton.knowledge.models import DoseRangeEntry, DrugInteractionEntry
from kinship.skeleton.types import JsonObject

Severity = Literal["info", "warning", "danger"]
SEVERITY_RANK: dict[str, int] = {"info": 0, "warning": 1, "danger": 2}
FLAGGED_SEVERITIES = frozenset({"warning", "danger"})
MAX_MEDICATIONS = 40

# Unit names to milligrams. NFKC folds the micro sign (U+00B5) into Greek mu (U+03BC).
UNIT_TO_MG: dict[str, float] = {
    "mg": 1.0,
    "milligram": 1.0,
    "milligrams": 1.0,
    "g": 1000.0,
    "gram": 1000.0,
    "grams": 1000.0,
    "mcg": 0.001,
    "\u03bcg": 0.001,
    "ug": 0.001,
    "microgram": 0.001,
    "micrograms": 0.001,
}
_DOSE = re.compile(
    r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)\s*"
    r"(?P<unit>micrograms?|milligrams?|grams?|mcg|\u03bcg|ug|mg|g)(?![a-z])"
)


@dataclass(frozen=True, slots=True)
class ListedMedication:
    """One medication as listed by the caregiver or in the message."""

    name: str
    ingredient: str  # normalized ingredient name used for every comparison
    dose: str


@dataclass(frozen=True, slots=True)
class InteractionFinding:
    drug_a: str
    drug_b: str
    severity: str
    mechanism: str
    source: str


@dataclass(frozen=True, slots=True)
class DoseWarning:
    drug: str
    dose: str
    dose_mg: float
    min_mg: float
    max_mg: float
    source: str


def parse_dose_mg(text: str) -> float | None:
    """The first amount-with-unit in ``text`` in milligrams, or None when there is none.

    Accepts "10 mg", "10mg", "1,000 mg", "0.5 g", "250 mcg", "250 µg", any letter case.
    """
    match = _DOSE.search(normalize_text(text))
    if match is None:
        return None
    number = float(match.group("number").replace(",", ""))
    return number * UNIT_TO_MG[match.group("unit")]


def read_medications(sources: Iterable[object]) -> list[tuple[str, str]]:
    """(name, dose) pairs from lists of strings or ``{"name"|"ingredient", "dose"}`` objects."""
    out: list[tuple[str, str]] = []
    for source in sources:
        if not isinstance(source, list):
            continue
        for item in cast("list[object]", source):
            if isinstance(item, Mapping):
                entry = cast("Mapping[str, object]", item)
                name = entry.get("ingredient") or entry.get("name")
                dose = entry.get("dose", "")
                if isinstance(name, str) and name.strip():
                    out.append((name, dose if isinstance(dose, str) else ""))
            elif isinstance(item, str) and item.strip():
                out.append((item, ""))
            if len(out) >= MAX_MEDICATIONS:
                return out
    return out


def find_interactions(
    ingredients: Sequence[str], text: str, table: Sequence[DrugInteractionEntry]
) -> list[InteractionFinding]:
    """KB pairs at warning or danger whose two drugs are both listed or both named in ``text``."""
    present = set(ingredients)
    findings: dict[frozenset[str], InteractionFinding] = {}
    for entry in table:
        if entry.severity not in FLAGGED_SEVERITIES:
            continue
        a, b = normalize_text(entry.drug_a), normalize_text(entry.drug_b)
        mentioned = {
            drug for drug in (a, b) if drug in present or (text and contains_phrase(text, drug))
        }
        if mentioned == {a, b}:
            key = frozenset({a, b})
            previous = findings.get(key)
            if previous is None or SEVERITY_RANK[entry.severity] > SEVERITY_RANK[previous.severity]:
                findings[key] = InteractionFinding(
                    drug_a=min(a, b),
                    drug_b=max(a, b),
                    severity=entry.severity,
                    mechanism=entry.mechanism,
                    source=entry.source,
                )
    return sorted(findings.values(), key=lambda f: (f.drug_a, f.drug_b))


def find_duplicates(medications: Sequence[ListedMedication]) -> list[str]:
    """Ingredients listed more than once."""
    seen: set[str] = set()
    repeated: set[str] = set()
    for med in medications:
        (repeated if med.ingredient in seen else seen).add(med.ingredient)
    return sorted(repeated)


def find_dose_warnings(
    medications: Sequence[ListedMedication], ranges: Sequence[DoseRangeEntry]
) -> list[DoseWarning]:
    """Listed doses outside the KB per-dose range for their ingredient."""
    by_drug = {normalize_text(entry.drug): entry for entry in ranges}
    warnings: list[DoseWarning] = []
    for med in medications:
        entry = by_drug.get(med.ingredient)
        mg = parse_dose_mg(med.dose) if entry is not None else None
        if entry is not None and mg is not None and not entry.min_mg <= mg <= entry.max_mg:
            warnings.append(
                DoseWarning(
                    drug=med.ingredient,
                    dose=med.dose,
                    dose_mg=mg,
                    min_mg=entry.min_mg,
                    max_mg=entry.max_mg,
                    source=entry.source,
                )
            )
    return sorted(warnings, key=lambda w: (w.drug, w.dose_mg))


def overall_severity(
    interactions: Sequence[InteractionFinding],
    duplicates: Sequence[str],
    dose_warnings: Sequence[DoseWarning],
) -> Severity:
    levels = [finding.severity for finding in interactions]
    if duplicates or dose_warnings:
        levels.append("warning")
    return cast("Severity", max(levels, key=SEVERITY_RANK.__getitem__, default="info"))


def as_json(items: Iterable[InteractionFinding | DoseWarning]) -> list[JsonObject]:
    """Findings as JSON objects (every field is a string or a number)."""
    return [cast("JsonObject", asdict(item)) for item in items]


def pairs_of(findings: Sequence[InteractionFinding]) -> set[frozenset[str]]:
    return {frozenset({f.drug_a, f.drug_b}) for f in findings}
