"""Contract-only manifest and independent-validation foundation tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Establish manifest and independent-validation foundations") and
.todo/specs/issue-8.feature, and validate against design/cli-json-contract.md
§4, §5, §6, §11, §12, and §14. No runtime
CLI or resolver behavior is implemented; all expectations are contract-derived
data validated by tests/manifest_validation.py.
"""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import pytest
from manifest_validation import (
    ManifestError,
    validate_case,
    validate_migration,
    validate_v2_diagnostic_vectors,
    validate_v2_kind_vectors,
    validate_v2_migration,
    validate_v2_reference_snapshots,
    validate_v2_reference_vectors,
    validate_v2_selection,
)

TESTS = Path(__file__).resolve().parent
MANIFESTS = TESTS / "fixtures" / "manifests"
FOUNDATION = MANIFESTS / "direct-call-minimal.json"
SYNTHETIC = TESTS / "synthetic"
V2 = SYNTHETIC / "v2"
V2_CORPUS = {
    "synthetic/v2-target": SYNTHETIC / "migration" / "v2-target.json",
    "synthetic/v2-python-kind-vectors": V2 / "python-kind-vectors.json",
    "synthetic/v2-reference-ownership-vectors": V2 / "reference-ownership-vectors.json",
    "synthetic/v2-diagnostic-conformance-vectors": V2 / "diagnostic-conformance-vectors.json",
    "synthetic/v2-reference-snapshot-vectors": V2 / "reference-snapshot-vectors.json",
}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _json_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _v2_migration_inputs() -> tuple[dict, dict, dict, dict[str, bytes], dict[str, bytes]]:
    prior_case = _load(FOUNDATION)
    target_case = _load(SYNTHETIC / "migration" / "v2-target.json")
    validate_case(target_case)
    kind_vectors = _load(SYNTHETIC / "v2" / "python-kind-vectors.json")
    reference_vectors = _load(SYNTHETIC / "v2" / "reference-ownership-vectors.json")
    diagnostic_vectors = _load(SYNTHETIC / "v2" / "diagnostic-conformance-vectors.json")
    snapshot_vectors = _load(SYNTHETIC / "v2" / "reference-snapshot-vectors.json")
    prior = {"foundation/direct-call-minimal": prior_case}
    changed = {
        "foundation/direct-call-minimal": copy.deepcopy(prior_case),
        "synthetic/v2-target": target_case,
        "synthetic/v2-python-kind-vectors": kind_vectors,
        "synthetic/v2-reference-ownership-vectors": reference_vectors,
        "synthetic/v2-diagnostic-conformance-vectors": diagnostic_vectors,
        "synthetic/v2-reference-snapshot-vectors": snapshot_vectors,
    }
    prior_bytes = {"foundation/direct-call-minimal": _json_bytes(prior_case)}
    changed_bytes = {
        "foundation/direct-call-minimal": _json_bytes(changed["foundation/direct-call-minimal"]),
        "synthetic/v2-target": _json_bytes(target_case),
        "synthetic/v2-python-kind-vectors": _json_bytes(kind_vectors),
        "synthetic/v2-reference-ownership-vectors": _json_bytes(reference_vectors),
        "synthetic/v2-diagnostic-conformance-vectors": _json_bytes(diagnostic_vectors),
        "synthetic/v2-reference-snapshot-vectors": _json_bytes(snapshot_vectors),
    }
    draft = _load(SYNTHETIC / "migration" / "migration-v2-good.json")
    return draft, prior, changed, prior_bytes, changed_bytes


def _whole_corpus_migration_inputs() -> tuple[dict, dict, dict, dict[str, bytes], dict[str, bytes]]:
    prior = {}
    prior_bytes = {}
    for path in sorted(MANIFESTS.glob("*.json")):
        case = _load(path)
        prior[case["case_id"]] = case
        prior_bytes[case["case_id"]] = path.read_bytes()

    changed = copy.deepcopy(prior)
    changed_bytes = dict(prior_bytes)
    for fixture, path in V2_CORPUS.items():
        changed[fixture] = _load(path)
        changed_bytes[fixture] = path.read_bytes()

    draft = _load(SYNTHETIC / "migration" / "migration-v2-good.json")
    return draft, prior, changed, prior_bytes, changed_bytes


def _git_paths(*args: str) -> set[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", *args],
        check=True,
        capture_output=True,
        text=True,
    )
    return set(result.stdout.splitlines())


def _published_v2_documents() -> dict[str, dict]:
    documents = {fixture: _load(path) for fixture, path in V2_CORPUS.items()}
    validate_case(documents["synthetic/v2-target"])
    validate_v2_kind_vectors(documents["synthetic/v2-python-kind-vectors"])
    validate_v2_reference_vectors(
        documents["synthetic/v2-reference-ownership-vectors"]
    )
    validate_v2_diagnostic_vectors(
        documents["synthetic/v2-diagnostic-conformance-vectors"]
    )
    validate_v2_reference_snapshots(
        documents["synthetic/v2-reference-snapshot-vectors"]
    )
    return documents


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


# claim: issue-8-SC-1/1/test_sc1_explicit_prior_and_target_corpus_selection
# claim text: Prior and target corpora are selected by explicit version pairs;
# implicit, ambiguous, and wrong-pair selections are rejected.
# scenario: Scenario: Explicit prior and target corpus selection
#   Given a prior V1 corpus and a target corpus identified by schema version 2 and query version 2
#   When the maintainer selects explicit schema-version and query-version pairs
#   Then the selected prior corpus is V1
#   And the selected target corpus is version pair (2, 2)
#   And no corpus selection is implicit or ambiguous
def test_sc1_explicit_prior_and_target_corpus_selection() -> None:
    draft = _load(SYNTHETIC / "migration" / "migration-v2-good.json")
    validate_v2_selection(draft["prior_version"], draft["target_version"])

    with pytest.raises(ManifestError, match="target_version must be an explicit version object"):
        validate_v2_selection(draft["prior_version"], None)
    ambiguous = {**draft["target_version"], "label": "latest"}
    with pytest.raises(ManifestError, match="must contain exactly"):
        validate_v2_selection(draft["prior_version"], ambiguous)


# claim: issue-8-DATA-1/Q1/test_data1_v2_target_pair_is_exact
# claim text: The approved target pair is exactly schema version 2 and query
# version 2; any other target pair fails.
# scenario: Scenario: Explicit prior and target corpus selection
#   Given a prior V1 corpus and a target corpus identified by schema version 2 and query version 2
#   When the maintainer selects explicit schema-version and query-version pairs
#   Then the selected prior corpus is V1
#   And the selected target corpus is version pair (2, 2)
#   And no corpus selection is implicit or ambiguous
def test_data1_v2_target_pair_is_exact() -> None:
    draft = _load(SYNTHETIC / "migration" / "migration-v2-good.json")
    assert draft["target_version"] == {"schema_version": 2, "query_version": 2}
    for target in (
        {"schema_version": 1, "query_version": 2},
        {"schema_version": 2, "query_version": 1},
        {"schema_version": 3, "query_version": 2},
    ):
        with pytest.raises(ManifestError, match="target corpus must be explicitly V2"):
            validate_v2_selection(draft["prior_version"], target)


# claim: issue-8-SC-9/7/test_sc9_v2_manifest_records_review_and_every_delta
# claim text: A reviewed per-fixture manifest lists every semantic and byte
# delta; behavior without a listed delta remains unchanged.
# scenario: Scenario: Reviewed manifest lists every fixture delta
#   Given a per-fixture migration manifest
#   When the maintainer reviews the target migration
#   Then the manifest lists every semantic and byte delta for each fixture
#   And the review outcome is recorded
#   And behavior without a listed delta remains unchanged
def test_sc9_v2_manifest_records_review_and_every_delta() -> None:
    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)

    unreviewed = copy.deepcopy(draft)
    unreviewed["review_outcome"] = ""
    with pytest.raises(ManifestError, match="review outcome"):
        validate_v2_migration(unreviewed, prior, changed, prior_bytes, changed_bytes)


# claim: issue-8-EXT-1/1.a/test_ext1_v2_prior_v1_rewrite_is_rejected
# claim text: If a proposed migration would change prior-corpus data, the
# migration is rejected and prior V1 data remains byte-for-byte unchanged.
# scenario: Scenario: Prior corpus rewrite rejects migration
#   Given a proposed migration would change prior-corpus data
#   When the maintainer reviews the migration
#   Then the migration is rejected
#   And prior V1 fixtures remain byte-for-byte unchanged
def test_ext1_v2_prior_v1_rewrite_is_rejected() -> None:
    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    changed["foundation/direct-call-minimal"]["expectation"]["result"]["status"] = "ambiguous"
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)

    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    changed_bytes["foundation/direct-call-minimal"] += b"\n"
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)


# claim: issue-8-EXT-5/7.a/test_ext5_v2_unlisted_semantic_or_byte_delta_is_rejected
# claim text: If an unlisted semantic or byte delta appears, the migration is
# rejected and unlisted behavior remains unchanged.
# scenario: Scenario: Unlisted migration delta rejects migration
#   Given a migration contains a semantic or byte delta omitted from the per-fixture manifest
#   When the maintainer reviews the migration
#   Then the migration is rejected
#   And unlisted behavior remains unchanged
# claim: issue-8-BR-3/Acceptance-3/test_ext5_v2_unlisted_semantic_or_byte_delta_is_rejected
# claim text: The suite includes discriminating negative checks for prose
#   variation, call-site ownership, unpinned kind mappings, and unlisted deltas.
# scenario: Scenario: Unlisted migration delta rejects migration
#   Given a migration contains a semantic or byte delta omitted from the per-fixture manifest
#   When the maintainer reviews the migration
#   Then the migration is rejected
#   And unlisted behavior remains unchanged
def test_ext5_v2_unlisted_semantic_or_byte_delta_is_rejected() -> None:
    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    unlisted_case = copy.deepcopy(changed["synthetic/v2-target"])
    unlisted_case["case_id"] = "synthetic/v2-unlisted"
    changed["synthetic/v2-unlisted"] = unlisted_case
    changed_bytes["synthetic/v2-unlisted"] = _json_bytes(unlisted_case)
    with pytest.raises(ManifestError, match="listed goldens must match exactly"):
        validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)

    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    draft["deltas"][0]["bytes"] = []
    with pytest.raises(ManifestError, match="byte delta"):
        validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)


# claim: issue-8-BR-1/Acceptance-1/test_br1_whole_corpus_migration_preserves_v1
# claim text: V1 fixtures remain byte-for-byte unchanged; target versions are explicit
#   and the migration manifest is reviewed.
# scenario: Scenario: Whole-corpus migration preserves V1 and records review
#   Given the complete V1 corpus and additive V2 target corpus
#   When the reviewed per-fixture migration manifest is validated
#   Then every V1 fixture remains byte-for-byte unchanged
#   And every semantic and byte delta is listed
#   And the operator review outcome is recorded
def test_br1_whole_corpus_migration_preserves_v1() -> None:
    changed_v1 = _git_paths(
        "--diff-filter=MDRT",
        "feat/issue-1-contract",
        "--",
        "tests/fixtures",
        "tests/synthetic",
    )
    assert not changed_v1

    draft, prior, changed, prior_bytes, changed_bytes = _whole_corpus_migration_inputs()
    validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)
    assert draft["reviewed_by"] == "operator"
    assert draft["review_outcome"] == "approved (operator review)"
    assert set(draft["goldens_changed"]) == set(V2_CORPUS)

    unlisted = copy.deepcopy(draft)
    unlisted["deltas"] = [
        delta for delta in unlisted["deltas"] if delta["fixture"] != "synthetic/v2-target"
    ]
    with pytest.raises(ManifestError, match="every semantic or byte delta"):
        validate_v2_migration(unlisted, prior, changed, prior_bytes, changed_bytes)


# claim: issue-8-BR-2/Acceptance-2/test_br2_migration_change_set_is_atomic
# claim text: Contract, affected fixtures/goldens, and validators land together.
# scenario: Scenario: Migration lands contract corpus and validators together
#   Given a reviewed migration changes published contract behavior
#   When the change set is presented for review
#   Then the contract, affected fixtures and goldens, and validators are included together
def test_br2_migration_change_set_is_atomic() -> None:
    changed = _git_paths("feat/issue-1-contract", "--")
    required = {
        "design/cli-json-contract.md",
        "tests/manifest_validation.py",
        "tests/synthetic/migration/migration-v2-good.json",
    }
    required.update(path.relative_to(TESTS.parent).as_posix() for path in V2_CORPUS.values())
    assert required <= changed


# claim: issue-8-SC-2/2/test_sc2_v2_normative_material
# claim text: A downstream implementer can derive every listed normative
#   conformance decision from the published target contract and corpus alone.
# scenario: Scenario: Normative graph semantics are self-derivable
#   Given a downstream implementer has only the target contract and corpus
#   When the implementer assesses schemas, stable codes, identity, call sites,
#   kind, ordering, and canonicalization
#   Then each conformance decision is derivable from the published normative material
#   And no hidden graph semantics are needed
def test_sc2_v2_normative_material() -> None:
    documents = _published_v2_documents()
    hidden = copy.deepcopy(documents["synthetic/v2-reference-snapshot-vectors"])
    hidden["conformance_expectations"]["hidden_semantics"] = "resolver-private"
    with pytest.raises(ManifestError, match="invalid schema"):
        validate_v2_reference_snapshots(hidden)


# claim: issue-8-GUAR/GUAR/test_guar_v2_downstream_material
# claim text: Downstream conformance and V1 preservation require only published
#   contract/corpus material, without hidden semantics or arbitrary prose.
# scenario: Scenario: Normative graph semantics are self-derivable
#   Given a downstream implementer has only the target contract and corpus
#   When the implementer assesses schemas, stable codes, identity, call sites,
#   kind, ordering, and canonicalization
#   Then each conformance decision is derivable from the published normative material
#   And no hidden graph semantics are needed
# scenario: Scenario: Prior corpus rewrite rejects migration
#   Given a proposed migration would change prior-corpus data
#   When the maintainer reviews the migration
#   Then the migration is rejected
#   And prior V1 fixtures remain byte-for-byte unchanged
# scenario: Scenario: Prose-only variation preserves conformance
#   Given two diagnostic outputs differ only in non-normative message prose
#   And normative schema, code, location, and ordering semantics hold
#   When a downstream implementer decides contract conformance
#   Then conformance remains valid
#   And an exact reference snapshot may differ
def test_guar_v2_downstream_material() -> None:
    _published_v2_documents()
    for path in sorted(MANIFESTS.glob("*.json")):
        manifest = _load(path)
        validate_case(manifest)
        assert (manifest["schema_version"], manifest["query_version"]) == (1, 1)

    diagnostic = _load(V2_CORPUS["synthetic/v2-diagnostic-conformance-vectors"])
    right = diagnostic["equivalence_cases"][0]["right"]["diagnostics"][0]
    right["message"] = "Another non-normative prose variant."
    right.pop("explanation", None)
    validate_v2_diagnostic_vectors(diagnostic)

    draft, prior, changed, prior_bytes, changed_bytes = _v2_migration_inputs()
    validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)
    prior_case = changed["foundation/direct-call-minimal"]
    prior_case["expectation"]["result"]["status"] = "ambiguous"
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_v2_migration(draft, prior, changed, prior_bytes, changed_bytes)
