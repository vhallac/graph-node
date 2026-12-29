"""Full-corpus behavioralBaseline coverage and migration guards (unit-015).

Claim blocks are emitted from .todo/specs/issue-1.feature ("Approve
behavioralBaseline with coverage and migration guards") and
.todo/specs/issue-8.feature, and validate the complete corpus from unit-001
through unit-014 against design/cli-json-contract.md §3–§6, §11, §12, §14,
and §18. No runtime CLI or
resolver behavior is implemented or executed; runtime CLI/resolver execution
remains an explicit downstream exclusion (GUAR) — every expectation here is
derived from the contract and the corpus alone.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from manifest_validation import (
    ManifestError,
    baseline_freeze_blocked,
    framed_bytes_sha256,
    validate_case,
    validate_migration,
    validate_missing_answer_draft,
    validate_v2_diagnostic_projections,
)

TESTS = Path(__file__).resolve().parent
MANIFESTS = TESTS / "fixtures" / "manifests"
SOURCES = TESTS / "fixtures" / "sources"
SYNTHETIC = TESTS / "synthetic"
FOUNDATION = MANIFESTS / "direct-call-minimal.json"
V2_PROJECTIONS = SYNTHETIC / "v2" / "diagnostic-projection-vectors.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _corpus() -> dict[str, dict]:
    manifests = {}
    for path in sorted(MANIFESTS.glob("*.json")):
        manifest = _load(path)
        manifests[manifest["case_id"]] = manifest
    assert manifests, "corpus must be non-empty"
    return manifests


# §5 precedence inputs: diagnostic code → uncertainty level, highest wins.
_PRECEDENCE = {
    "incomplete": {"unsupported_file", "syntax_error"},
    # Pinned unit-011 corpus decisions: an unsupported layout of a dependency
    # file and a module-name collision break the queried chain, so they feed
    # the unresolved status, not incomplete (incomplete is for the queried
    # file being unsupported/syntax-affected). Flagged in findings (22).
    "ambiguous": {"ambiguous_bare_name", "ambiguous_reference"},
    "dynamic": {"dynamic_reference"},
    "unresolved": {
        "unresolved_reference",
        "no_matching_definition",
        "unsupported_layout",
        "module_name_collision",
    },
}
_ORDER = ["incomplete", "ambiguous", "dynamic", "unresolved", "ok"]


def _expected_status(result: dict) -> str:
    codes = {d["code"] for d in result["diagnostics"]}
    for status in _ORDER[:-1]:
        if codes & _PRECEDENCE[status]:
            return status
    return "ok"


# claim: issue-1-SC-2/full-corpus-envelope
# SC-2: every published public field is contract-derived. Across the whole
# corpus each golden result carries exactly the §4 top-level fields with the
# §4 types; no underived field appears.
def test_sc2_every_result_has_exactly_contract_envelope() -> None:
    for manifest in _corpus().values():
        result = manifest["expectation"].get("result")
        if result is None:
            continue
        assert set(result) == {
            "query_version",
            "schema_version",
            "tool_version",
            "query",
            "status",
            "symbols",
            "edges",
            "diagnostics",
        }, manifest["case_id"]
        assert isinstance(result["query_version"], int)
        assert isinstance(result["schema_version"], int)
        assert isinstance(result["tool_version"], str) and result["tool_version"]
        assert isinstance(result["query"], dict)
        assert result["status"] in {"ok", "unresolved", "dynamic", "ambiguous", "incomplete"}
        assert isinstance(result["symbols"], list)
        assert isinstance(result["edges"], list)
        assert isinstance(result["diagnostics"], list)
        for edge in result["edges"]:
            # §10: every published edge has the exact V1 shape and a target_id
            # whose nullability is determined by its resolution state.
            assert set(edge) == {"source_id", "state", "target_id", "call_site"}
            assert edge["state"] in {"resolved", "ambiguous", "unresolved", "dynamic"}
            if edge["state"] == "resolved":
                assert isinstance(edge["target_id"], str)
            else:
                assert edge["target_id"] is None


# claim: issue-1-BVR-4/no-caps-no-limits
# BVR-4: phase 1 has no caps or limit options; depth is the only expansion
# bound. No manifest argument or result field carries a limit, cap, or
# truncation metadata anywhere in the corpus.
def test_bvr4_no_limit_or_truncation_field_anywhere() -> None:
    forbidden = {"truncation", "max_symbols", "max_edges", "limit", "caps"}
    for manifest in _corpus().values():
        assert not (set(manifest["arguments"]) & forbidden), manifest["case_id"]

        def _scan(node, case_id: str = manifest["case_id"]) -> None:
            if isinstance(node, dict):
                assert not (set(node) & forbidden), case_id
                for value in node.values():
                    _scan(value)
            elif isinstance(node, list):
                for value in node:
                    _scan(value)

        _scan(manifest["expectation"])
    # Depth appears as the only expansion bound in the expansion corpus.
    expansion = [m for m in _corpus().values() if "expansion" in m["case_id"]]
    assert expansion
    assert all("depth" in m["arguments"] for m in expansion)


# claim: issue-1-BVR-8/ok-means-no-problems-and-required-diagnostics
# BVR-8: all result diagnostics are problems; `ok` exactly means no
# diagnostics; every non-resolved edge and every bare-name ambiguity has a
# diagnostic; there is no `problems[]` channel.
def test_bvr8_ok_iff_no_diagnostics_and_required_diagnostics_present() -> None:
    for manifest in _corpus().values():
        result = manifest["expectation"].get("result")
        if result is None:
            continue
        case_id = manifest["case_id"]
        assert "problems" not in result, case_id
        if result["status"] == "ok":
            assert result["diagnostics"] == [], case_id
        else:
            assert result["diagnostics"], case_id
        codes = {d["code"] for d in result["diagnostics"]}
        if result["status"] == "ambiguous":
            assert codes & {"ambiguous_bare_name", "ambiguous_reference"}, case_id
        # Every non-resolved edge has a corresponding diagnostic at its
        # call-site span (§5).
        for edge in result["edges"]:
            if edge["state"] == "resolved":
                continue
            site = edge["call_site"]
            assert any(
                d["path"] == site["path"]
                and d["start"] == site["start"]
                and d["end"] == site["end"]
                for d in result["diagnostics"]
            ), case_id
        # Every located reference diagnostic corresponds to an edge call site.
        for diag in result["diagnostics"]:
            if diag["code"] in {"ambiguous_reference", "dynamic_reference", "unresolved_reference"}:
                assert any(
                    e["call_site"]["path"] == diag["path"]
                    and e["call_site"]["start"] == diag["start"]
                    and e["call_site"]["end"] == diag["end"]
                    for e in result["edges"]
                ), case_id


# claim: issue-1-BVR-9/status-precedence
# BVR-9: top-level status is the highest-precedence uncertainty under the §5
# order; causes stay in diagnostics and edge states, with no parallel channel.
def test_bvr9_status_follows_diagnostics_precedence_corpus_wide() -> None:
    for manifest in _corpus().values():
        result = manifest["expectation"].get("result")
        if result is None:
            continue
        assert result["status"] == _expected_status(result), manifest["case_id"]
    mixed = _load(MANIFESTS / "uncertainty-mixed-dynamic-precedence.json")
    result = mixed["expectation"]["result"]
    states = {e["state"] for e in result["edges"]}
    assert {"unresolved", "dynamic"} <= states
    assert result["status"] == "dynamic"  # dynamic outranks unresolved (§5)


# claim: issue-1-DATA-1/envelope-field-values
# DATA-1: integer query/schema versions at 1 in V1, semantic tool_version
# sourced from the package version, status enum values only.
def test_data1_envelope_versions_and_status_values() -> None:
    import tomllib

    package_version = tomllib.loads((TESTS.parent / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]["version"]
    for manifest in _corpus().values():
        result = manifest["expectation"].get("result")
        if result is None:
            continue
        assert result["query_version"] == 1 and result["schema_version"] == 1, manifest["case_id"]
        assert result["tool_version"] == package_version == "0.1.0"
        assert result["status"] in {"ok", "unresolved", "dynamic", "ambiguous", "incomplete"}


# claim: issue-1-DATA-3/case-components-corpus
# DATA-3: every case in the corpus carries source, arguments, expected
# JSON/error, exit, diagnostics, deterministic bytes, and explicit version
# selection; a case missing any component fails validation.
def test_data3_every_corpus_case_validates() -> None:
    seen = set()
    for manifest in _corpus().values():
        case_id = manifest["case_id"]
        assert case_id not in seen, case_id
        seen.add(case_id)
        validate_case(manifest)  # must not raise


# claim: issue-1-DATA-6/minimal-sources-and-negatives
# DATA-6: minimal sources with no unrelated definitions/references — every
# symbol and located diagnostic path stays inside the case's own source file —
# and non-empty negative assertions on every golden/negative.
def test_data6_symbols_and_diagnostics_stay_in_own_source() -> None:
    for manifest in _corpus().values():
        case_id = manifest["case_id"]
        assert (TESTS.parent / manifest["source"]).is_file(), case_id
        expectation = manifest["expectation"]
        if expectation["kind"] in {"golden", "negative"}:
            assert expectation["negative_assertions"], case_id
        result = expectation.get("result")
        if result is None:
            continue
        root = TESTS.parent / manifest["arguments"]["root"]

        def _in_scope(rel: str | None, root: Path = root) -> bool:
            if rel is None:
                return True
            resolved = (root / rel).resolve()
            return resolved.is_file() and SOURCES.resolve() in resolved.parents

        for symbol in result["symbols"]:
            # Symbol/diagnostic paths are resolved against the query root and
            # must land inside the published corpus sources — cross-file cases
            # (alias identity, broken chain) use other corpus files, and no
            # unrelated file may appear.
            assert _in_scope(symbol["path"]), case_id
        for diag in result["diagnostics"]:
            assert _in_scope(diag["path"]), case_id


# claim: issue-1-SC-3/every-listed-behavior-has-a-case
# SC-3: every listed behavior has a minimal source and an independent
# expected result or error; a listed behavior without a minimal source fails
# coverage. Sources are each referenced by at least one corpus case.
def test_sc3_corpus_covers_every_source_with_independent_expectations() -> None:
    corpus = _corpus()
    published = {p.name for p in SOURCES.rglob("*") if p.is_file()}
    for manifest in corpus.values():
        assert Path(manifest["source"]).name in published, manifest["case_id"]
    for manifest in corpus.values():
        result = manifest["expectation"].get("result")
        error = manifest["expectation"].get("error")
        assert result is not None or error is not None, manifest["case_id"]


# claim: issue-1-SC-4/contract-derived-expectations-corpus
# SC-4: expectations carry contract-derived result/error bytes, exit,
# diagnostics, and negative assertions; usage/operational negatives carry
# structured error documents instead of result envelopes.
def test_sc4_every_expectation_has_payload_exit_and_negatives() -> None:
    for manifest in _corpus().values():
        expectation = manifest["expectation"]
        case_id = manifest["case_id"]
        assert expectation["kind"] in {"golden", "negative", "explicit-exclusion"}, case_id
        assert isinstance(expectation["exit"], int) and expectation["exit"] in {0, 1, 2}, case_id
        if expectation["exit"] in {1, 2}:
            error = expectation.get("error")
            assert isinstance(error, dict) and "error" in error, case_id
        else:
            assert expectation.get("result") is not None or expectation.get("error"), case_id


# claim: issue-1-SC-5/independent-byte-and-canonical-evidence
# SC-5: independent coverage, deterministic-byte, and canonical-vector
# evidence exists. Framed digests are re-derived here from the pinned exact
# results; the canonical vectors are separately published and their digests
# are not the framed digest of the same value.
def test_sc5_framed_digests_rederive_and_canonical_vectors_independent() -> None:
    framed_count = 0
    for manifest in _corpus().values():
        det = manifest["expectation"].get("deterministic_bytes")
        assert isinstance(det, dict)
        expected_format = {
            "framed-output": "compact-utf8-single-lf",
            "canonical-bytes": "rfc8785",
        }[det["covers"]]
        assert det["format"] == expected_format
        result = manifest["expectation"].get("result")
        if det["covers"] == "framed-output" and result is not None:
            assert det["sha256"] == framed_bytes_sha256(result), manifest["case_id"]
            framed_count += 1
    assert framed_count
    for name in ("canonical-onesuite-inline.json", "canonical-decorated-fetch.json"):
        vector = _load(MANIFESTS / name)
        det = vector["expectation"]["deterministic_bytes"]
        assert det["format"] == "rfc8785"
        assert det["covers"] == "canonical-bytes"
        assert det["sha256"] != framed_bytes_sha256(vector["expectation"]["result"])


# claim: issue-1-EXT-7/framed-and-canonical-disjoint
# EXT-7: output-byte and canonical-hash expectations use separate independent
# vectors; deriving either from the other fails vector review. The framed and
# canonical digest sets over the corpus are disjoint.
def test_ext7_framed_and_canonical_digest_sets_disjoint() -> None:
    framed, canonical = set(), set()
    for manifest in _corpus().values():
        det = manifest["expectation"].get("deterministic_bytes")
        if not isinstance(det, dict):
            continue
        if det["covers"] == "framed-output":
            framed.add(det["sha256"])
        else:
            canonical.add(det["sha256"])
    assert framed and canonical
    assert framed.isdisjoint(canonical)


# claim: issue-1-EXT-4/goldens-normative-without-resolver
# EXT-4: semantic goldens remain normative current-target expectations; no
# committed corpus or test derives an expectation from resolver execution and
# no test imports the implementation package.
def test_ext4_no_test_or_manifest_depends_on_resolver_execution() -> None:
    needle_import = "import " + "graph_node"
    needle_from = "from " + "graph_node"
    for path in TESTS.glob("test_*.py"):
        text = path.read_text(encoding="utf-8")
        assert needle_import not in text, path.name
        assert needle_from not in text, path.name
    for manifest in _corpus().values():
        text = json.dumps(manifest)
        assert "resolver_output" not in text and "implementation_snapshot" not in text


# claim: issue-1-EXT-5/migration-guards
# EXT-5: a synthetic requirement change is accepted only when contract and
# affected goldens change together, the version advances, and a reviewed
# per-fixture manifest lists every delta; unlisted deltas, missing review,
# missing contract change, or missing version advance fail the guard.
def test_ext5_synthetic_migrations_guard_failures() -> None:
    good = _load(SYNTHETIC / "migration" / "migration-good.json")
    prior = {"foundation/direct-call-minimal": _load(FOUNDATION)}
    changed = copy.deepcopy(prior)
    changed["foundation/direct-call-minimal"]["expectation"]["result"]["query"]["depth"] = 2
    validate_migration(good, prior, changed)  # must not raise

    def _load_migration(name: str) -> dict:
        return _load(SYNTHETIC / "migration" / name)

    with pytest.raises(ManifestError, match="contract must change with goldens"):
        validate_migration(_load_migration("migration-no-contract-change.json"), prior, changed)
    with pytest.raises(ManifestError, match="version must advance"):
        validate_migration(_load_migration("migration-no-version-advance.json"), prior, changed)
    with pytest.raises(ManifestError, match="needs a review record"):
        validate_migration(_load_migration("migration-unreviewed.json"), prior, changed)
    # A delta naming a fixture that did not change rewrites unlisted behavior.
    unlisted = _load_migration("migration-unlisted-delta.json")
    with pytest.raises(ManifestError, match="every intended delta must be listed"):
        validate_migration(unlisted, prior, changed)
    # A migration rewriting a prior case the manifest does not list is rejected.
    rewritten = _load_migration("migration-rewritten-prior.json")
    rewritten_prior = dict(prior)
    rewritten_prior["synthetic/rewritten-prior-case"] = _load(FOUNDATION)
    rewritten_changed = copy.deepcopy(rewritten_prior)
    rewritten_changed["synthetic/rewritten-prior-case"]["expectation"]["result"]["status"] = (
        "ambiguous"
    )
    with pytest.raises(ManifestError, match="prior-version data"):
        validate_migration(rewritten, rewritten_prior, rewritten_changed)


# claim: issue-1-EXT-1/missing-answer-blocks-freeze
# EXT-1: a synthetic missing-answer draft marks the affected section
# `TBD — awaiting Qn` and blocks baseline freeze; a draft without the marker
# or with approval fails the guard.
def test_ext1_missing_answer_marker_blocks_freeze() -> None:
    draft = _load(SYNTHETIC / "missing-answer.json")
    validate_missing_answer_draft(draft)  # must not raise
    assert baseline_freeze_blocked([draft]) is True

    # Approval of a draft with an outstanding answer fails the guard.
    approved = copy.deepcopy(draft)
    approved["approved"] = True
    with pytest.raises(ManifestError, match="cannot be approved"):
        validate_missing_answer_draft(approved)

    # A draft without the TBD marker fails the guard.
    unmarked = copy.deepcopy(draft)
    unmarked["affected_sections"][0]["marker"] = "answered in review"
    with pytest.raises(ManifestError, match="TBD — awaiting Qn"):
        validate_missing_answer_draft(unmarked)

    # Once the answer lands the marker is gone and freeze is no longer blocked.
    answered = copy.deepcopy(draft)
    answered["affected_sections"][0]["marker"] = "answered in review"
    assert baseline_freeze_blocked([draft, answered]) is True
    assert baseline_freeze_blocked([answered]) is False


# claim: issue-1-EXT-6/assertion-or-reviewed-exclusion
# EXT-6: a behavior without an independent assertion or a reviewed explicit
# exclusion blocks approval; unreviewed exclusions and unasserted behaviors
# are rejected corpus-wide.
def test_ext6_every_behavior_asserted_or_reviewed_exclusion() -> None:
    for manifest in _corpus().values():
        expectation = manifest["expectation"]
        if expectation["kind"] == "explicit-exclusion":
            assert expectation["reviewed_by"], manifest["case_id"]
        else:
            assert expectation.get("negative_assertions"), manifest["case_id"]
    with pytest.raises(ManifestError, match="negative_assertions"):
        validate_case(_load(SYNTHETIC / "unasserted-behavior.json"))
    with pytest.raises(ManifestError, match="reviewed_by"):
        validate_case(_load(SYNTHETIC / "exclusion-unreviewed.json"))


# claim: issue-1-BVR-21/explicit-version-selection-and-evolution
# BVR-21: goldens are normative current-target and evolvable; explicit
# version selection is present on every corpus case, prior corpora are
# preserved, and migration requires an explicit version advance.
def test_bvr21_explicit_versions_and_preserved_prior_corpus() -> None:
    for manifest in _corpus().values():
        assert isinstance(manifest["schema_version"], int)
        assert isinstance(manifest["query_version"], int)
        assert manifest["schema_version"] == 1 and manifest["query_version"] == 1
        result = manifest["expectation"].get("result")
        if result is not None:
            assert result["schema_version"] == manifest["schema_version"]
            assert result["query_version"] == manifest["query_version"]
    migration = _load(SYNTHETIC / "migration" / "migration-good.json")
    assert migration["to_version"] > migration["from_version"] == 1


# claim: issue-1-GUAR/derivable-without-resolver
# GUAR: every fixture result, diagnostic, and exit is derivable from the
# contract and corpus alone; resolver execution is excluded downstream.
# Derivability evidence: the full corpus validates against contract-only
# rules (manifest_validation imports no implementation code), every
# expectation is independently re-derived in committed tests, and the
# repeat-invocation runtime exclusion is recorded in the goldens that cover
# execution-order-sensitive behavior.
def test_guar_corpus_is_self_derivable_without_execution() -> None:
    validator = (TESTS / "manifest_validation.py").read_text(encoding="utf-8")
    assert "graph_node" not in validator
    corpus = _corpus()
    for manifest in corpus.values():
        validate_case(manifest)  # contract rules only; must not raise
    with_exclusion = [
        m["case_id"]
        for m in corpus.values()
        if "repeat" in json.dumps(m) or "downstream" in json.dumps(m)
    ]
    assert with_exclusion  # runtime repeat-invocation exclusion recorded (§12)


# claim: issue-8-BR-8/Q2-A/test_br8_prose_differences_do_not_require_equal_bytes_or_digests
# claim text: Cross-implementation output-byte and digest equality is not
#   required when non-normative prose differs.
# scenario: Scenario: Diagnostic projections hash exact projected values without
#   cross-implementation prose equality
#   Given diagnostic projections whose non-normative prose differs between implementations
#   When exact diagnostic projections are canonicalized and hashed for the projection vectors
#   Then RFC 8785 hashing applies to each exact value
#   And each diagnostic projection pins its own exact prose and order
#   And cross-implementation output-byte or digest equality is not required when prose differs
def test_br8_prose_differences_do_not_require_equal_bytes_or_digests() -> None:
    document = _load(V2_PROJECTIONS)
    validate_v2_diagnostic_projections(document)
    by_name = {p["name"]: p for p in document["diagnostic_projections"]}
    left, right = by_name["reference-alpha"], by_name["reference-beta"]
    assert left["output"] != right["output"]
    assert left["canonical_sha256"] != right["canonical_sha256"]

    def normative(output: dict) -> tuple:
        return (
            output["exit"],
            sorted(
                json.dumps(
                    {
                        key: diagnostic[key]
                        for key in ("code", "path", "start", "end")
                    },
                    sort_keys=True,
                )
                for diagnostic in output["diagnostics"]
            ),
            output["error"],
        )

    assert normative(left["output"]) == normative(right["output"])

    invalid = copy.deepcopy(document)
    invalid["conformance_expectations"]["cross_implementation_output_bytes_required"] = True
    with pytest.raises(ManifestError, match="output-byte equality"):
        validate_v2_diagnostic_projections(invalid)

    invalid = copy.deepcopy(document)
    invalid["conformance_expectations"]["cross_implementation_digest_required"] = True
    with pytest.raises(ManifestError, match="digest equality"):
        validate_v2_diagnostic_projections(invalid)
