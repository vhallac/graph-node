"""Contract-only dynamic/unresolved/no-match corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish dynamic, unresolved, and no-match cases") and validate against
design/cli-json-contract.md §2, §4, §5, §6, §7, §8, §9, §10, §11, §12, §13,
and §14. No runtime CLI or resolver behavior is implemented; every
expectation is contract-derived data validated by tests/manifest_validation.py.
Symbol IDs, body hashes, and framed output bytes are independently re-derived
from the pinned Tree-sitter grammar (ADR 002) and RFC 8785 canonical
serialization (§7.5, §8.4, §12, §13).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

import pytest
from manifest_validation import (
    ManifestError,
    framed_bytes_sha256,
    validate_case,
    validate_v2_reference_vectors,
)

TESTS = Path(__file__).resolve().parent
MANIFESTS = TESTS / "fixtures" / "manifests"
SOURCES = TESTS / "fixtures" / "sources"

DYNAMIC = MANIFESTS / "uncertainty-dynamic-null-target.json"
UNRESOLVED = MANIFESTS / "uncertainty-unresolved-null-target.json"
MIXED = MANIFESTS / "uncertainty-mixed-dynamic-precedence.json"
NO_MATCH = MANIFESTS / "uncertainty-no-match-empty.json"

ALL = (DYNAMIC, UNRESOLVED, MIXED, NO_MATCH)

DISPATCHER_ID = "b2f831ef57edf999056ac92c344580278a852673e8dedb0e6541a89778bf0e1b"
CALLER_ID = "2c48c81083eac8e60fcac82c10e9a52d02bd9a4a70781ed7c410713f499bb0b0"
MIXED_ID = "890c826e839693bec2bbb6a4cba6cd90ffcdbf326f5bd57637dc5e48e739d56f"

SYMBOL_FIELDS = {
    "id",
    "qualified_name",
    "kind",
    "language",
    "path",
    "start",
    "end",
    "signature",
    "body_hash",
    "call_sites",
}
EDGE_FIELDS = {"source_id", "state", "target_id", "call_site"}
DIAG_FIELDS = {"code", "message", "path", "start", "end"}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _body_slice(text: bytes, symbol: dict) -> bytes:
    """Re-derive the §8.4 body slice without the resolver.

    The pinned Tree-sitter `block` node starts at the first statement (the
    first non-whitespace byte after the header line) and ends at the
    definition end (§8.2). For these minimal single-suite sources that scan
    reproduces the block span exactly.
    """
    signature = symbol["signature"]
    start_offset = symbol["start"]["offset"]
    header_start = text.index(signature.encode("utf-8"), start_offset)
    newline = text.index(b"\n", header_start + len(signature))
    block_start = newline + 1
    while text[block_start] in b" \t":
        block_start += 1
    return text[block_start : symbol["end"]["offset"]]


def _symbol_id(symbol: dict) -> str:
    """Re-derive the §7.5 snapshot-scoped identity without the resolver."""
    identity = [
        symbol["language"],
        symbol["qualified_name"],
        symbol["kind"],
        symbol["path"],
        symbol["start"],
    ]
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# claim: issue-1-SC-3/uncertainty-sources
# SC-3: minimal sources exist for dynamic dispatch, unresolved references,
# and a query with no matching definition — no unrelated content (DATA-6).
def test_sc3_uncertainty_sources_are_minimal() -> None:
    text = (SOURCES / "dynamic_dispatch.py").read_text(encoding="utf-8")
    # One indirection through a local binding; the call target is not
    # statically determinable from the analyzed root.
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["handler", "dispatcher"]
    assert "runner = handler" in text and "return runner()" in text
    text = (SOURCES / "unresolved_refs.py").read_text(encoding="utf-8")
    # A reference to a name with no definition anywhere in the analyzed root.
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["caller"]
    assert "return missing()" in text
    text = (SOURCES / "mixed_uncertainty.py").read_text(encoding="utf-8")
    # One symbol holding both a dynamic and an unresolved reference.
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["handler", "mixed"]
    assert "return unresolved_name() + runner()" in text


# claim: issue-1-SC-4/uncertainty-goldens
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never resolver snapshots.
def test_sc4_goldens_are_contract_shaped_with_negatives() -> None:
    for path in ALL:
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] == 0
        assert expectation["error"] is None
        assert isinstance(expectation["negative_assertions"], list)
        assert expectation["negative_assertions"]
        result = expectation["result"]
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
        assert result["query_version"] == 1 and result["schema_version"] == 1
        assert result["tool_version"] == "0.1.0"
        assert result["query"] == manifest["arguments"]


def test_sc4_deterministic_bytes_match_framed_result() -> None:
    for path in ALL:
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["result"])


# claim: issue-1-EXT-2/uncertainty-never-guesses
# EXT-2: uncertain targets use `dynamic` or `unresolved` states, never
# textual guesses; a no-match query invents nothing.
def test_ext2_uncertain_edges_never_carry_textual_targets() -> None:
    for path in (DYNAMIC, UNRESOLVED, MIXED):
        result = _load(path)["expectation"]["result"]
        assert result["status"] in {"dynamic", "unresolved"}
        for edge in result["edges"]:
            assert edge["state"] in {"dynamic", "unresolved"}
            # Null target_id exactly: no guessed name, no candidate_ids, no reason.
            assert edge["target_id"] is None
            assert "candidate_ids" not in edge and "reason" not in edge


def test_ext2_no_match_invents_nothing() -> None:
    result = _load(NO_MATCH)["expectation"]["result"]
    assert result["status"] == "unresolved"
    # The empty no-match graph: no symbols, no edges, no lookalike target.
    assert result["symbols"] == []
    assert result["edges"] == []
    codes = [d["code"] for d in result["diagnostics"]]
    assert codes == ["no_matching_definition"]


# claim: issue-1-EXT-4/uncertainty-goldens-are-normative
# EXT-4: semantic fixtures retain normative current-target goldens without
# resolver implementation; identities and body hashes re-derive independently.
def test_ext4_symbol_ids_and_body_hashes_rederive_independently() -> None:
    checks = {
        DYNAMIC: [DISPATCHER_ID],
        UNRESOLVED: [CALLER_ID],
        MIXED: [MIXED_ID],
    }
    for path, expected_ids in checks.items():
        result = _load(path)["expectation"]["result"]
        assert [s["id"] for s in result["symbols"]] == expected_ids
        for symbol in result["symbols"]:
            assert _symbol_id(symbol) == symbol["id"]
            assert set(symbol) == SYMBOL_FIELDS
            text = (TESTS.parent / "tests" / "fixtures" / "sources" / symbol["path"]).read_bytes()
            body = _body_slice(text, symbol)
            assert hashlib.sha256(body).hexdigest() == symbol["body_hash"]
            # The body slice is the real source bytes (§8.4).
            assert symbol["body_hash"] != hashlib.sha256(symbol["signature"].encode()).hexdigest()


# claim: issue-1-BVR-8/uncertainty-diagnostics-are-problems
# BVR-8: every result diagnostic is a problem; every non-resolved edge and
# every bare ambiguity has a diagnostic; `ok` never coexists with one.
def test_bvr8_every_non_resolved_edge_has_a_diagnostic() -> None:
    for path in (DYNAMIC, UNRESOLVED, MIXED):
        result = _load(path)["expectation"]["result"]
        assert result["status"] != "ok"
        assert result["diagnostics"]
        # Exactly one diagnostic per non-resolved edge, at its call-site span.
        assert len(result["diagnostics"]) == len(result["edges"])
        for diag, edge in zip(result["diagnostics"], result["edges"], strict=True):
            assert set(diag) == DIAG_FIELDS
            assert diag["path"] == edge["call_site"]["path"]
            assert diag["start"] == edge["call_site"]["start"]
            assert diag["end"] == edge["call_site"]["end"]
        assert "problems" not in result


def test_bvr8_diagnostic_codes_match_edge_states() -> None:
    assert _load(DYNAMIC)["expectation"]["result"]["diagnostics"][0]["code"] == "dynamic_reference"
    assert (
        _load(UNRESOLVED)["expectation"]["result"]["diagnostics"][0]["code"]
        == "unresolved_reference"
    )
    mixed_codes = [d["code"] for d in _load(MIXED)["expectation"]["result"]["diagnostics"]]
    assert mixed_codes == ["unresolved_reference", "dynamic_reference"]


# claim: issue-1-BVR-9/uncertainty-status-precedence
# BVR-9: status precedence is `incomplete` > `ambiguous` > `dynamic` >
# `unresolved` > `ok`; causes remain in diagnostics and edge states only.
def test_bvr9_dynamic_outranks_unresolved_in_mixed_case() -> None:
    result = _load(MIXED)["expectation"]["result"]
    states = {edge["state"] for edge in result["edges"]}
    assert states == {"dynamic", "unresolved"}
    # The mixed-uncertainty result selects the higher-precedence status.
    assert result["status"] == "dynamic"
    # Causes remain in diagnostics and per-edge states: no parallel channel.
    assert "problems" not in result
    per_edge = {e["state"] for e in result["edges"]}
    assert per_edge == states


def test_bvr9_single_uncertainty_selects_its_own_status() -> None:
    assert _load(DYNAMIC)["expectation"]["result"]["status"] == "dynamic"
    assert _load(UNRESOLVED)["expectation"]["result"]["status"] == "unresolved"
    # No-match alone selects unresolved, not ok (a diagnostic is present).
    assert _load(NO_MATCH)["expectation"]["result"]["status"] == "unresolved"


# claim: issue-1-BVR-16/uncertainty-edge-shape
# BVR-16: every analyzed reference emits one V1 edge; only resolved edges have
# string target_id values; other states use null and omit candidate_ids/reason.
def test_bvr16_every_analyzed_reference_emits_an_edge() -> None:
    # dispatcher: one dynamic reference; caller: one unresolved reference;
    # mixed: one dynamic + one unresolved reference. No edge-less reference.
    assert len(_load(DYNAMIC)["expectation"]["result"]["edges"]) == 1
    assert len(_load(UNRESOLVED)["expectation"]["result"]["edges"]) == 1
    assert len(_load(MIXED)["expectation"]["result"]["edges"]) == 2
    for path in (DYNAMIC, UNRESOLVED, MIXED):
        result = _load(path)["expectation"]["result"]
        ids = {s["id"] for s in result["symbols"]}
        for edge in result["edges"]:
            assert set(edge) == EDGE_FIELDS
            assert edge["source_id"] in ids
            assert (
                edge["call_site"]["path"]
                == json.loads(path.read_text())["source"].split("/")[-1]
            )
    # All target_id values are null for non-resolved states (§10).
    for path in (DYNAMIC, UNRESOLVED, MIXED):
        for edge in _load(path)["expectation"]["result"]["edges"]:
            assert edge["target_id"] is None


def test_bvr16_null_targets_sort_and_diagnostics_order_by_span() -> None:
    result = _load(MIXED)["expectation"]["result"]
    # §10 edge order: null targets tie, then call-site start ascends.
    starts = [e["call_site"]["start"]["offset"] for e in result["edges"]]
    assert starts == sorted(starts) == [54, 74]
    # §11.2 diagnostic order follows the same span order.
    dstarts = [d["start"]["offset"] for d in result["diagnostics"]]
    assert dstarts == [54, 74]


# claim: issue-1-BVR-20/uncertainty-decision-table
# BVR-20: no-match and uncertain results are reliable result documents —
# stdout result JSON, no stderr error document, exit 0.
def test_bvr20_uncertainty_results_are_reliable_exit_zero() -> None:
    for path in ALL:
        expectation = _load(path)["expectation"]
        # A reliable result document: result JSON on stdout (never stderr),
        # no structured error document, exit 0 (§6 decision table).
        assert expectation["error"] is None
        assert expectation["exit"] == 0
        assert expectation["result"] is not None
        # No usage or operational error appears in result diagnostics (§11.1).
        for diag in expectation["diagnostics"]:
            assert diag["code"] not in {"usage_error", "operational_error"}


# claim: issue-1-DATA-3/uncertainty-case-components
# DATA-3: every case manifest carries the required components with explicit
# version selection (§14).
def test_data3_manifests_carry_required_components() -> None:
    required = {"case_id", "schema_version", "query_version", "source", "arguments", "expectation"}
    for path in ALL:
        manifest = _load(path)
        assert required <= set(manifest), path.name
        assert manifest["schema_version"] == 1 and manifest["query_version"] == 1
        assert manifest["arguments"]["root"] == "tests/fixtures/sources"
        assert (TESTS.parent / manifest["source"]).exists()
        expectation = manifest["expectation"]
        assert expectation["error"] is None
        assert isinstance(expectation["diagnostics"], list)


# claim: issue-1-DATA-6/uncertainty-negatives-and-minimality
# DATA-6: every golden carries independent negative assertions and the
# sources stay minimal with no unrelated definitions/references.
def test_data6_negatives_present_and_specific() -> None:
    for path in ALL:
        negatives = _load(path)["expectation"]["negative_assertions"]
        assert negatives
        for assertion in negatives:
            assert isinstance(assertion, str) and assertion
            # Each negative assertion cites its contract anchor (§-reference).
            assert re.search(r"§|BVR-|EXT-", assertion), (path.name, assertion)


def test_data6_sources_stay_minimal() -> None:
    limits = {
        "dynamic_dispatch.py": 7,
        "unresolved_refs.py": 2,
        "mixed_uncertainty.py": 7,
    }
    for name, max_lines in limits.items():
        text = (SOURCES / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) <= max_lines, name


# claim: issue-1-GUAR/uncertainty-contract-derivable
# GUAR: every fixture result, diagnostic, and exit is derivable from the
# contract and corpus alone; resolver execution is excluded.
def test_guar_expectations_are_contract_derivable_without_resolver() -> None:
    for path in ALL:
        manifest = _load(path)
        expectation = manifest["expectation"]
        # Every channel component is present as data: result, error, exit,
        # diagnostics, deterministic bytes (§4–§6, §12).
        assert expectation["result"] is not None
        assert expectation["error"] is None
        assert isinstance(expectation["exit"], int)
        assert expectation["diagnostics"] == expectation["result"]["diagnostics"]
        assert expectation["deterministic_bytes"]["sha256"] == framed_bytes_sha256(
            expectation["result"]
        )
        # Negative assertions pin what must NOT appear; nothing requires a
        # downstream implementation decision to evaluate.
        for assertion in expectation["negative_assertions"]:
            assert isinstance(assertion, str) and assertion


def test_guar_no_match_stays_valid_baseline_without_execution() -> None:
    # The normative no-match golden remains a valid baseline artifact: its
    # expectations hold as data, with no resolver run needed to pass (§14).
    manifest = _load(NO_MATCH)
    validate_case(manifest)
    result = manifest["expectation"]["result"]
    assert result["status"] == "unresolved"
    assert result["symbols"] == [] and result["edges"] == []


def test_all_manifests_reject_structural_corruption() -> None:
    with pytest.raises(ManifestError):
        broken = _load(DYNAMIC)
        del broken["expectation"]
        validate_case(broken)


# claim: issue-8-EXT-3/4.a/test_ext3_unresolved_and_dynamic_have_no_incoming_call_site
# claim text: Unresolved and dynamic references receive no incoming resolved
#   call site and retain their edges and diagnostics.
# scenario: Scenario: Unresolved and dynamic references never gain incoming resolved call sites
#   Given a reference with resolution state unresolved or dynamic
#   When the maintainer publishes the target corpus
#   Then no incoming resolved call site is assigned for the reference
#   And the reference remains represented by its edge or diagnostic record
def test_ext3_unresolved_and_dynamic_have_no_incoming_call_site() -> None:
    document = _load(TESTS / "synthetic" / "v2" / "reference-ownership-vectors.json")
    validate_v2_reference_vectors(document)
    for state in ("unresolved", "dynamic"):
        reference = next(
            reference for reference in document["references"] if reference["edge"]["state"] == state
        )
        site = reference["edge"]["call_site"]
        assert all(site not in symbol["call_sites"] for symbol in document["symbols"])
        assert reference["diagnostic"]["code"] == f"{state}_reference"

        invalid = copy.deepcopy(document)
        source = next(
            symbol
            for symbol in invalid["symbols"]
            if symbol["id"] == reference["edge"]["source_id"]
        )
        source["call_sites"].append(site)
        with pytest.raises(ManifestError, match="uncertain reference"):
            validate_v2_reference_vectors(invalid)
