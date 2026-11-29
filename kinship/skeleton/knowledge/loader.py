"""Load, validate, cache, and resolve reviewed KINSHIP knowledge documents.

Spec: Phase 3.5 Task 2. The loader is intentionally synchronous because it reads local versioned
configuration; workers call it before their async tool work and never use it for network I/O.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar, TypeVar, cast

import yaml

from kinship.skeleton.errors import KBLoadError
from kinship.skeleton.knowledge.models import (
    BenefitsRule,
    CheckinCadenceEntry,
    DangerSignEntry,
    DoseRangeEntry,
    DrugInteractionEntry,
    RedFlagEntry,
    TeachBackRubric,
)

ModelT = TypeVar("ModelT")
_DOC_URI = re.compile(
    r"kb://(?P<app>[a-z][a-z0-9_]{2,63})/(?P<path>[a-z0-9_]+(?:/[a-z0-9_]+)*)"
    r"@(?P<version>[0-9A-Za-z.]{1,20})(?:#(?P<anchor>[a-z0-9_-]{1,100}))?"
)
_DOC_VERSION = re.compile(r"<!--\s*version:\s*([0-9A-Za-z.]{1,20})\s*-->")


class KBLoader:
    """Validated local KB access with a per-process cache."""

    # Keyed by KB root as well as document, so loaders over different roots never share entries.
    _cache: ClassVar[dict[tuple[str, str, str], object]] = {}

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or Path(__file__).resolve().parents[2] / "apps"

    def _app_root(self, app_id: str) -> Path:
        path = self.root / app_id / "knowledge"
        if not path.is_dir():
            raise KBLoadError(f"knowledge base does not exist: {path}")
        return path

    def _load_list(self, app_id: str, relative: str, model: type[ModelT]) -> tuple[ModelT, ...]:
        key = (str(self.root), app_id, relative)
        cached = self._cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]  # cache is keyed by requested model
        path = self._app_root(app_id) / relative
        if not path.is_file():
            raise KBLoadError(f"knowledge document does not exist: {path}")
        try:
            raw: object = yaml.safe_load(path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                raw_entries = cast("list[object]", raw)
                entries = [
                    cast("dict[str, object]", entry)
                    for entry in raw_entries
                    if isinstance(entry, dict)
                ]
            elif isinstance(raw, dict):
                raw_dict = cast("dict[str, object]", raw)
                value = raw_dict.get("entries", [])
                raw_entries = cast("list[object]", value) if isinstance(value, list) else []
                entries = [
                    cast("dict[str, object]", entry)
                    for entry in raw_entries
                    if isinstance(entry, dict)
                ]
            else:
                entries = []
            if not entries:
                raise KBLoadError(f"knowledge document has no entries: {path}")
            parsed = cast(
                "tuple[ModelT, ...]",
                tuple(cast("Any", model).model_validate(entry) for entry in entries),
            )
        except KBLoadError:
            raise
        except Exception as exc:
            raise KBLoadError(f"invalid knowledge document {path}: {exc}") from exc
        self._cache[key] = parsed
        return parsed

    def load_red_flags(self, app_id: str) -> tuple[RedFlagEntry, ...]:
        return self._load_list(app_id, "red_flags.yaml", RedFlagEntry)

    def load_drug_interactions(self, app_id: str) -> tuple[DrugInteractionEntry, ...]:
        return self._load_list(app_id, "drug_interactions.yaml", DrugInteractionEntry)

    def load_dose_ranges(self, app_id: str) -> tuple[DoseRangeEntry, ...]:
        """Reviewed per-dose ranges. Absent until a sourced table is added; then every entry
        must carry its source and reviewer like any other KB document."""
        if not (self._app_root(app_id) / "dose_ranges.yaml").is_file():
            return ()
        return self._load_list(app_id, "dose_ranges.yaml", DoseRangeEntry)

    def load_benefits_rules(self, app_id: str) -> tuple[BenefitsRule, ...]:
        return self._load_list(app_id, "benefits_rules.yaml", BenefitsRule)

    def load_danger_signs(
        self, app_id: str, condition: str | None = None
    ) -> tuple[DangerSignEntry, ...]:
        directory = self._app_root(app_id) / "danger_signs"
        paths = [directory / f"{condition}.yaml"] if condition else sorted(directory.glob("*.yaml"))
        entries: list[DangerSignEntry] = []
        for path in paths:
            entries.extend(
                self._load_list(
                    app_id, str(path.relative_to(self._app_root(app_id))), DangerSignEntry
                )
            )
        return tuple(entries)

    def load_teach_back_rubric(self, app_id: str, topic: str) -> TeachBackRubric:
        key = (str(self.root), app_id, f"teach_back:{topic}")
        cached = self._cache.get(key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        path = self._app_root(app_id) / "teach_back_rubrics" / f"{topic}.yaml"
        try:
            rubric = TeachBackRubric.model_validate(
                yaml.safe_load(path.read_text(encoding="utf-8"))
            )
        except Exception as exc:
            raise KBLoadError(f"invalid teach-back rubric {path}: {exc}") from exc
        self._cache[key] = rubric
        return rubric

    def load_checkin_cadence(self, app_id: str) -> tuple[CheckinCadenceEntry, ...]:
        return self._load_list(app_id, "post_discharge_checkins.yaml", CheckinCadenceEntry)

    def resolve_document(self, uri: str) -> str | None:  # noqa: PLR0911 - one exit per rule
        """Resolve ``kb://app/path@version#anchor`` to reviewed markdown content.

        The version must equal the document's ``<!-- version:N -->`` marker, and the path must
        stay inside the app's knowledge directory (found by .kiro/pbt/citation-properties.py:
        any version was accepted and ``..`` segments could read files outside the KB).
        """
        match = _DOC_URI.fullmatch(uri)
        if match is None:
            return None
        app_id, path_part, version, anchor = match.group("app", "path", "version", "anchor")
        relative = "documents/benefits.md" if path_part == "benefits/phase3" else f"{path_part}.md"
        try:
            root = self._app_root(app_id).resolve()
        except KBLoadError:
            return None
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        content = path.read_text(encoding="utf-8")
        declared = _DOC_VERSION.search(content)
        if declared is None or declared.group(1) != version:
            return None
        if not anchor:
            return content
        marker = f"<!-- anchor:{anchor} -->"
        if marker not in content:
            return None
        return content.split(marker, 1)[1].split("<!-- anchor:", 1)[0].strip()
