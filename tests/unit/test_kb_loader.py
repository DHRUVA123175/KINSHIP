"""Phase 3.5 KB loader validation and document resolution tests."""

from __future__ import annotations

from kinship.skeleton.knowledge.loader import KBLoader


def test_all_phase3_knowledge_sources_load_and_are_cited() -> None:
    loader = KBLoader()
    assert len(loader.load_red_flags("a_family_caregiver")) >= 12
    assert len(loader.load_drug_interactions("a_family_caregiver")) >= 19
    assert len(loader.load_benefits_rules("a_family_caregiver")) >= 6
    assert len(loader.load_danger_signs("b_post_discharge")) >= 12
    assert (
        loader.load_teach_back_rubric("b_post_discharge", "medication_adherence").pass_threshold
        == 0.8
    )
    assert [entry.day for entry in loader.load_checkin_cadence("b_post_discharge")] == [
        3,
        7,
        14,
        30,
    ]


def test_benefits_document_resolves_by_version_and_anchor() -> None:
    loader = KBLoader()
    content = loader.resolve_document("kb://a_family_caregiver/benefits/phase3@1#part-a")
    assert content is not None
    assert "Medicare Part A" in content
    assert loader.resolve_document("kb://a_family_caregiver/benefits/missing@1#x") is None
