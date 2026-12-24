"""Contract-only manifest and independent-validation foundation tests (unit-004).

Claim blocks are emitted from .todo/specs/issue-1.feature
("Establish manifest and independent-validation foundations") and validate
against design/cli-json-contract.md §4, §5, §6, §11, §12, and §14. No runtime
CLI or resolver behavior is implemented; all expectations are contract-derived
data validated by tests/manifest_validation.py.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from manifest_validation import ManifestError, validate_case, validate_migration

TESTS = Path(__file__).resolve().parent
FOUNDATION = TESTS / "fixtures" / "manifests" / "direct-call-minimal.json"
SYNTHETIC = TESTS / "synthetic"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# claim: issue-1-DATA-3/manifest-components
# DATA-3: fixture data carries source, arguments, expected JSON/error, exit,
# diagnostics, deterministic bytes, and explicit version selection; a case
# missing any required component or with ambiguous version selection is
# rejected.
def test_data3_foundation_manifest_carries_every_component() -> None:
    manifest = _load(FOUNDATION)
    validate_case(manifest)  # must not raise
    expectation = manifest["expectation"]
    assert manifest["source"].endswith("direct_call_minimal.py")
    assert isinstance(manifest["arguments"], dict)
    assert expectation["exit"] == 0
    assert expectation["diagnostics"] == []
    assert expectation["deterministic_bytes"]["format"] == "compact-utf8-single-lf"
    assert manifest["schema_version"] == 1 and manifest["query_version"] == 1


def test_data3_missing_component_rejected() -> None:
    manifest = _load(SYNTHETIC / "invalid-missing-version.json")
    with pytest.raises(ManifestError, match="schema_version must be an explicit integer"):
        validate_case(manifest)


def test_data3_deterministic_bytes_sha_matches_framed_result() -> None:
    from manifest_validation import framed_bytes_sha256

    manifest = _load(FOUNDATION)
    expectation = manifest["expectation"]
    assert expectation["deterministic_bytes"]["covers"] == "framed-output"
    assert (
        expectation["deterministic_bytes"]["sha256"]
        == framed_bytes_sha256(expectation["result"])
    )


# claim: issue-1-SC-3/version-selected-cases
# SC-3: every case identifies its minimal source, arguments, expected result
# or error, exit status, diagnostics, deterministic expectation, and explicit
# schema/query version; version selection is never implicit (§14).
def test_sc3_explicit_versions_present_and_integer() -> None:
    manifest = _load(FOUNDATION)
    validate_case(manifest)
    assert isinstance(manifest["schema_version"], int)
    assert isinstance(manifest["query_version"], int)


def test_sc3_ambiguous_version_selection_rejected() -> None:
    manifest = _load(FOUNDATION)
    manifest["query_version"] = "1"
    with pytest.raises(ManifestError, match="query_version must be an explicit integer"):
        validate_case(manifest)


# claim: issue-1-SC-4/independent-assertions
# SC-4: golden/negative cases are contract-derived and carry independent
# negative assertions; an expectation missing result/error bytes, exit,
# diagnostics, or negative assertions fails validation.
def test_sc4_golden_has_contract_derived_payload_and_negatives() -> None:
    manifest = _load(FOUNDATION)
    expectation = manifest["expectation"]
    result = expectation["result"]
    # Contract-shaped envelope: §4 top-level fields exactly.
    assert set(result) == {
        "query_version",
        "schema_version",
        "tool_version",
        "query",
        "status",
        "symbols",
        "edges",
        "diagnostics",
    }
    assert expectation["negative_assertions"]
    validate_case(manifest)


def test_sc4_expectation_without_negative_assertions_rejected() -> None:
    manifest = _load(SYNTHETIC / "unasserted-behavior.json")
    with pytest.raises(ManifestError, match="negative_assertions"):
        validate_case(manifest)


# claim: issue-1-EXT-6/unasserted-behavior-rejected
# EXT-6: a behavior without an independent assertion or a reviewed explicit
# exclusion blocks approval; unreviewed exclusions are rejected.
def test_ext6_reviewed_exclusion_accepted() -> None:
    manifest = _load(FOUNDATION)
    manifest["expectation"] = {
        "kind": "explicit-exclusion",
        "reviewed_by": "product-owner (test-only synthetic review)",
        "deterministic_bytes": manifest["expectation"]["deterministic_bytes"],
    }
    validate_case(manifest)


def test_ext6_unreviewed_exclusion_rejected() -> None:
    manifest = _load(SYNTHETIC / "exclusion-unreviewed.json")
    with pytest.raises(ManifestError, match="reviewed_by"):
        validate_case(manifest)


# claim: issue-1-BVR-21/normative-evolvable-goldens
# BVR-21: goldens are normative current-target and evolvable; explicit
# version selection, prior-corpus retention, and reviewed migration manifests
# govern change; prior-version data and unlisted behavior stay unchanged.
def test_bvr21_migration_with_all_guards_accepted() -> None:
    prior = {"foundation/direct-call-minimal": _load(FOUNDATION)}
    changed = copy.deepcopy(prior)
    changed["foundation/direct-call-minimal"]["expectation"]["result"]["status"] = "ambiguous"
    draft = _load(SYNTHETIC / "migration" / "migration-good.json")
    validate_migration(draft, prior, changed)


def test_bvr21_migration_rewriting_prior_corpus_rejected() -> None:
    # A synthetic migration that rewrites a prior case the manifest does not
    # list (goldens_changed names a different case) is rejected.
    prior = {
        "foundation/direct-call-minimal": _load(FOUNDATION),
        "synthetic/rewritten-prior-case": _load(FOUNDATION),
    }
    changed = copy.deepcopy(prior)
    changed["synthetic/rewritten-prior-case"]["expectation"]["result"]["status"] = "ambiguous"
    draft = _load(SYNTHETIC / "migration" / "migration-good.json")
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_migration(draft, prior, changed)


# claim: issue-1-EXT-5/migration-guards
# EXT-5: a test-only requirement-change draft is rejected unless contract and
# affected goldens change together, the appropriate version advances, a
# reviewed per-fixture migration manifest lists every intended delta,
# prior-version data remains unchanged, and unlisted behavior remains
# unchanged.
def _prior_and_changed() -> tuple[dict, dict]:
    prior = {"foundation/direct-call-minimal": _load(FOUNDATION)}
    changed = copy.deepcopy(prior)
    changed["foundation/direct-call-minimal"]["expectation"]["result"]["status"] = "ambiguous"
    return prior, changed


def test_ext5_contract_must_change_with_goldens() -> None:
    prior, changed = _prior_and_changed()
    draft = _load(SYNTHETIC / "migration" / "migration-no-contract-change.json")
    with pytest.raises(ManifestError, match="contract must change with goldens"):
        validate_migration(draft, prior, changed)


def test_ext5_version_must_advance() -> None:
    prior, changed = _prior_and_changed()
    draft = _load(SYNTHETIC / "migration" / "migration-no-version-advance.json")
    with pytest.raises(ManifestError, match="version must advance"):
        validate_migration(draft, prior, changed)


def test_ext5_review_record_required() -> None:
    prior, changed = _prior_and_changed()
    draft = _load(SYNTHETIC / "migration" / "migration-unreviewed.json")
    with pytest.raises(ManifestError, match="review record"):
        validate_migration(draft, prior, changed)


def test_ext5_every_delta_must_be_listed() -> None:
    prior, changed = _prior_and_changed()
    draft = _load(SYNTHETIC / "migration" / "migration-unlisted-delta.json")
    with pytest.raises(ManifestError, match="every intended delta must be listed"):
        validate_migration(draft, prior, changed)


def test_ext5_prior_version_data_remains_unchanged() -> None:
    prior = {
        "foundation/direct-call-minimal": _load(FOUNDATION),
        "synthetic/untouched-prior": _load(FOUNDATION),
    }
    changed = copy.deepcopy(prior)
    changed["foundation/direct-call-minimal"]["expectation"]["result"]["status"] = "ambiguous"
    changed["synthetic/untouched-prior"]["expectation"]["exit"] = 1
    draft = _load(SYNTHETIC / "migration" / "migration-rewritten-prior.json")
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_migration(draft, prior, changed)
