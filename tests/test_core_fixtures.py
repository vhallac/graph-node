"""Contract-only core corpus tests: direct-call and textual-lookalike cases.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish direct-call and textual-lookalike cases") and validate against
design/cli-json-contract.md §1, §4, §5, §6, §7, §8, §9, §10, §11, §12, §13, and
§14. No runtime CLI or resolver behavior is implemented; every expectation is
contract-derived data validated by tests/manifest_validation.py. Body hashes
and symbol IDs are independently derived from the pinned Tree-sitter grammar
(ADR 002) and RFC 8785 canonical serialization (§7.5, §8.4, §13).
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
SYNTHETIC = TESTS / "synthetic"

DIRECT_CALL = MANIFESTS / "direct-call-edge.json"
LOOKALIKE = MANIFESTS / "textual-lookalike-comment-string.json"
LOOKALIKE_ABSENT = MANIFESTS / "textual-lookalike-absent.json"

CALLEE_ID = "99de81a38ab3b9f46208b418556102640691c73c6b84d8f2b9954e1f0e92ae71"
CALLER_ID = "6e66f9e183ec6d0b4d5d7b280bc5a62f1d3021e5026e39b3e533ea722346d9c1"
REAL_ID = "5d95cf0118b82a2a621bd21f15e82a304b40bd5ab4d657fffc6ccb56e2c36ae9"



def _body_slice(text: bytes, symbol: dict) -> bytes:
    """Re-derive the §8.4 body slice without the resolver.

    The pinned Tree-sitter `block` node starts at the first statement (the
    first non-whitespace byte after the header line) and ends at the
    definition end (§8.2: the definition ends at the block node's end). For
    these minimal single-suite sources that scan reproduces the block span
    exactly.
    """
    signature = symbol["signature"]
    start_offset = symbol["start"]["offset"]
    header_start = text.index(signature.encode("utf-8"), start_offset)
    newline = text.index(b"\n", header_start + len(signature))
    block_start = newline + 1
    while text[block_start] in b" \t":
        block_start += 1
    return text[block_start : symbol["end"]["offset"]]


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


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# claim: issue-1-SC-3/direct-call-minimal-source
# SC-3: a minimal source exists for the direct-call behavior; the source
# contains exactly the two definitions and one call — no unrelated content
# (DATA-6 minimality).
def test_sc3_direct_call_source_is_minimal() -> None:
    text = (SOURCES / "direct_call_edge.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["callee", "caller"]
    # Exactly one call reference exists: caller's body calls callee(); the
    # only other '(' after each name is on its own def line.
    assert re.findall(r"\b\w+\(", text, flags=re.MULTILINE) == [
        "callee(",
        "caller(",
        "callee(",
    ]


def test_sc3_lookalike_source_is_minimal() -> None:
    text = (SOURCES / "textual_lookalike.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["real"]
    # The lookalikes exist only as a comment and a string literal.
    assert "# def ghost():" in text
    assert '"def ghost():"' in text
    assert not re.search(r"^def ghost\(", text, flags=re.MULTILINE)


# claim: issue-1-SC-4/current-target-golden
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never resolver snapshots.
def test_sc4_goldens_are_contract_shaped_with_negatives() -> None:
    for path in (DIRECT_CALL, LOOKALIKE, LOOKALIKE_ABSENT):
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] in {0, 2}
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
    for path in (DIRECT_CALL, LOOKALIKE, LOOKALIKE_ABSENT):
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["result"])


# claim: issue-1-EXT-4/normative-golden-without-resolver
# EXT-4: semantic fixtures retain normative current-target goldens without
# resolver implementation; nothing here executes or requires the resolver.
def test_ext4_goldens_stand_without_resolver() -> None:
    manifest = _load(DIRECT_CALL)
    edge = manifest["expectation"]["result"]["edges"][0]
    assert edge["state"] == "resolved"
    assert edge["target_id"] == CALLEE_ID
    # Normative values are literal contract-derived data, not computed mocks:
    # the manifest is static JSON validated in full elsewhere.
    assert manifest["expectation"]["result"]["status"] == "ok"


# claim: issue-1-BVR-16/edge-record-shape
# BVR-16: the analyzed reference emits exactly one V1 edge; the resolved edge
# has a string target_id and no candidate_ids/reason fields; a non-resolved
# edge carries target_id null and omits candidate_ids/reason.
def test_bvr16_resolved_edge_shape_and_order() -> None:
    result = _load(DIRECT_CALL)["expectation"]["result"]
    assert len(result["edges"]) == 1
    edge = result["edges"][0]
    assert set(edge) == EDGE_FIELDS
    assert edge["source_id"] == CALLER_ID
    assert edge["state"] == "resolved"
    assert isinstance(edge["target_id"], str) and edge["target_id"] == CALLEE_ID
    assert edge["call_site"] == {
        "path": "direct_call_edge.py",
        "start": {"row": 5, "col": 11, "offset": 54},
        "end": {"row": 5, "col": 19, "offset": 62},
    }
    assert "candidate_ids" not in edge and "reason" not in edge


def test_bvr16_unresolved_case_has_no_edges() -> None:
    result = _load(LOOKALIKE_ABSENT)["expectation"]["result"]
    assert result["edges"] == []
    assert result["symbols"] == []


# claim: issue-1-DATA-2/record-fields-derived
# DATA-2: symbol records carry qualified identity, kind, language, definition
# location, signature, full body hash, call sites, and edge targets/states —
# each independently derived from the pinned grammar and contract.
def test_data2_symbol_records_fully_derived() -> None:
    symbols = _load(DIRECT_CALL)["expectation"]["result"]["symbols"]
    assert [s["qualified_name"] for s in symbols] == [
        "direct_call_edge.callee",
        "direct_call_edge.caller",
    ]
    for symbol in symbols:
        assert set(symbol) == SYMBOL_FIELDS
        assert symbol["language"] == "python"
        assert symbol["kind"] == "function"
        # §7.4/§7.5: identity = sha256(RFC 8785 canonical bytes of
        # [language, qualified_name, kind, path, start_position]).
        identity = [
            symbol["language"],
            symbol["qualified_name"],
            symbol["kind"],
            symbol["path"],
            symbol["start"],
        ]
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        assert symbol["id"] == _sha256(canonical.encode("utf-8"))
        # §8.4: body hash is over the exact pinned block-node source slice.
        text = (SOURCES / symbol["path"]).read_bytes()
        assert symbol["body_hash"] == _sha256(_body_slice(text, symbol))
    # §9 ordering: symbols sorted by (path, start, qualified_name, kind, id).
    starts = [s["start"]["offset"] for s in symbols]
    assert starts == sorted(starts)
    # §9: call sites sorted by (path, start, end).
    callee = symbols[0]
    assert callee["call_sites"] == [
        {
            "path": "direct_call_edge.py",
            "start": {"row": 5, "col": 11, "offset": 54},
            "end": {"row": 5, "col": 19, "offset": 62},
        }
    ]


def test_data2_lookalike_record_derived() -> None:
    symbol = _load(LOOKALIKE)["expectation"]["result"]["symbols"][0]
    assert set(symbol) == SYMBOL_FIELDS
    assert symbol["qualified_name"] == "textual_lookalike.real"
    assert symbol["id"] == REAL_ID
    identity = [
        symbol["language"],
        symbol["qualified_name"],
        symbol["kind"],
        symbol["path"],
        symbol["start"],
    ]
    canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
    assert symbol["id"] == _sha256(canonical.encode("utf-8"))
    text = (SOURCES / symbol["path"]).read_bytes()
    assert symbol["body_hash"] == _sha256(_body_slice(text, symbol))


# claim: issue-1-DATA-3/case-components
# DATA-3: every case carries source, arguments, expected JSON, exit,
# diagnostics, deterministic bytes, and explicit version selection; ambiguity
# is rejected by the validator.
def test_data3_core_cases_complete_and_versioned() -> None:
    for path in (DIRECT_CALL, LOOKALIKE, LOOKALIKE_ABSENT):
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        assert manifest["source"].startswith("tests/fixtures/sources/")
        assert manifest["schema_version"] == 1 and manifest["query_version"] == 1
        expectation = manifest["expectation"]
        assert expectation["result"] is not None
        assert isinstance(expectation["exit"], int)
        assert isinstance(expectation["diagnostics"], list)
        assert expectation["deterministic_bytes"]["format"] == "compact-utf8-single-lf"


def test_data3_ambiguous_version_rejected() -> None:
    manifest = _load(DIRECT_CALL)
    del manifest["schema_version"]
    with pytest.raises(ManifestError, match="schema_version must be an explicit integer"):
        validate_case(manifest)


# claim: issue-1-DATA-6/negative-assertions-and-minimality
# DATA-6: minimal sources with no unrelated definitions/references; lookalike
# cases assert absent edges and diagnostics rather than textual calls.
def test_data6_lookalikes_assert_absence_not_textual_calls() -> None:
    manifest = _load(LOOKALIKE)
    negatives = " ".join(manifest["expectation"]["negative_assertions"])
    assert "emits no symbol record and no edge" in negatives
    assert "no edge record exists anywhere in the result" in negatives
    result = manifest["expectation"]["result"]
    assert result["edges"] == []
    assert [s["qualified_name"] for s in result["symbols"]] == ["textual_lookalike.real"]


def test_data6_absent_case_asserts_unresolved_shape() -> None:
    manifest = _load(LOOKALIKE_ABSENT)
    expectation = manifest["expectation"]
    result = expectation["result"]
    assert result["status"] == "unresolved"
    assert result["symbols"] == [] and result["edges"] == []
    assert len(result["diagnostics"]) == 1
    diag = result["diagnostics"][0]
    assert diag["code"] == "no_matching_definition"
    assert diag["path"] is None and diag["start"] is None and diag["end"] is None
    assert expectation["exit"] == 0
    # §6: a no-match result is reliable; no stderr payload is expected.
    assert expectation["error"] is None


# claim: issue-1-GUAR/derivable-without-resolver
# GUAR: every fixture result, diagnostic, and exit is derivable from the
# contract and corpus alone; resolver execution is excluded from derivation.
def test_guar_expectations_are_static_contract_data() -> None:
    for path in (DIRECT_CALL, LOOKALIKE, LOOKALIKE_ABSENT):
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        # No derivation hooks, resolver references, or computed fields exist:
        # the expectation is literal JSON validated against the contract.
        for key in expectation:
            assert not key.startswith("resolver")
        assert expectation["exit"] in {0, 2}
        assert expectation["deterministic_bytes"]["sha256"] == framed_bytes_sha256(
            expectation["result"]
        )


def test_guar_no_match_coexists_only_with_contract_status() -> None:
    # §6/§5: the absent-symbol case carries exactly the query-level diagnostic
    # and no usage/operational error document inside the result.
    diag = _load(LOOKALIKE_ABSENT)["expectation"]["result"]["diagnostics"][0]
    assert diag["code"] == "no_matching_definition"
    assert "usage" not in json.dumps(diag) and "exit 2" not in json.dumps(diag)


# claim: issue-8-SC-4/4/test_sc4_resolved_incoming_reference_owns_target_call_site
# claim text: Every incoming resolved reference site belongs to the target
#   symbol's call_sites and to no other symbol's call_sites.
# scenario: Scenario: Incoming resolved reference belongs to target call sites
#   Given a resolved reference site incoming to a target symbol
#   When the maintainer publishes the target corpus
#   Then the target symbol's call sites contain that reference site
#   And no other symbol owns the site
# claim: issue-8-BR-3/Acceptance-3/test_sc4_resolved_incoming_reference_owns_target_call_site
# claim text: The suite includes discriminating negative checks for prose
#   variation, call-site ownership, unpinned kind mappings, and unlisted deltas.
# scenario: Scenario: Incoming resolved reference belongs to target call sites
#   Given a resolved reference site incoming to a target symbol
#   When the maintainer publishes the target corpus
#   Then the target symbol's call sites contain that reference site
#   And no other symbol owns the site
def test_sc4_resolved_incoming_reference_owns_target_call_site() -> None:
    document = _load(SYNTHETIC / "v2" / "reference-ownership-vectors.json")
    validate_v2_reference_vectors(document)
    resolved = next(
        reference
        for reference in document["references"]
        if reference["edge"]["state"] == "resolved"
    )
    target_id = resolved["edge"]["target_id"]
    target = next(symbol for symbol in document["symbols"] if symbol["id"] == target_id)
    assert resolved["edge"]["call_site"] in target["call_sites"]

    invalid = copy.deepcopy(document)
    invalid_target = next(symbol for symbol in invalid["symbols"] if symbol["id"] == target_id)
    invalid_target["call_sites"] = []
    with pytest.raises(ManifestError, match="resolved incoming reference"):
        validate_v2_reference_vectors(invalid)

    # Dual ownership: the same site in a second symbol's call_sites is rejected.
    dual_owner = copy.deepcopy(document)
    other = next(symbol for symbol in dual_owner["symbols"] if symbol["id"] != target_id)
    other["call_sites"].append(copy.deepcopy(resolved["edge"]["call_site"]))
    with pytest.raises(ManifestError, match="must appear only in target call_sites"):
        validate_v2_reference_vectors(dual_owner)


# claim: issue-8-SC-5/4/test_sc5_outgoing_references_remain_represented
# claim text: Every outgoing reference remains represented by its edge, with a
#   diagnostic also retained for each uncertain reference.
# scenario: Scenario: Outgoing reference remains represented
#   Given an outgoing reference from a source symbol
#   When the maintainer publishes the target corpus
#   Then the outgoing reference remains represented in the published edge or diagnostic records
def test_sc5_outgoing_references_remain_represented() -> None:
    document = _load(SYNTHETIC / "v2" / "reference-ownership-vectors.json")
    validate_v2_reference_vectors(document)
    for reference in document["references"]:
        assert reference["edge"] is not None
        if reference["edge"]["state"] != "resolved":
            assert reference["diagnostic"] is not None

    invalid = copy.deepcopy(document)
    invalid["references"][0]["edge"] = None
    invalid["references"][0]["diagnostic"] = None
    with pytest.raises(ManifestError, match="edge representation"):
        validate_v2_reference_vectors(invalid)
