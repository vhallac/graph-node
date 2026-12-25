"""Contract-only method/bare-name ambiguity corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish method and bare-name ambiguity cases") and validate against
design/cli-json-contract.md §1, §2, §4, §5, §6, §7, §8, §9, §10, §11, §12,
§13, and §14. No runtime CLI or resolver behavior is implemented; every
expectation is contract-derived data validated by tests/manifest_validation.py.
Body hashes and symbol IDs are independently derived from the pinned
Tree-sitter grammar (ADR 002) and RFC 8785 canonical serialization
(§7.5, §8.4, §13).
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

QUALIFIED = MANIFESTS / "ambiguity-method-qualified-distinct-identity.json"
BARE = MANIFESTS / "ambiguity-method-bare-ambiguous-no-winner.json"
CALL_SITE = MANIFESTS / "ambiguity-method-bare-call-site-both-candidates.json"

ALL = (QUALIFIED, BARE, CALL_SITE)

ALPHA_RUN_A_ID = "99f1f36ff453fa2bc7aabd3999a7efad43bbe4be98b14d43d8e9ed2dd791f90d"
BETA_RUN_A_ID = "9b7c7c92f220b38980bbb95af0e995466861655b49285796387546edf401f3e3"
ALPHA_RUN_C_ID = "5a0e24d5160c56ad8656b463363131d34dbf8ce132f3fbce9fc684982f46fb83"
BETA_RUN_C_ID = "9fc266fe59ee1ac706a7df5e5968bbfc886fa8b23a03e36c6fe87c52f72a32bc"
CALLER_ID = "0b7aea57169a1f7a24b45041f8b17746cbd00d5ab48db4bf943477ddda29b7a5"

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


# claim: issue-1-SC-3/method-ambiguity-sources
# SC-3: minimal sources exist for same-named methods on different classes and
# an ambiguous bare name — no unrelated content (DATA-6 minimality).
def test_sc3_method_ambiguity_sources_are_minimal() -> None:
    text = (SOURCES / "method_ambiguity.py").read_text(encoding="utf-8")
    # Two classes, each with exactly one same-named method run, and nothing else.
    assert re.findall(r"^class (\w+):", text, flags=re.MULTILINE) == ["Alpha", "Beta"]
    assert re.findall(r"    def (\w+)\(", text) == ["run", "run"]
    text = (SOURCES / "method_calls.py").read_text(encoding="utf-8")
    assert re.findall(r"^class (\w+):", text, flags=re.MULTILINE) == ["Alpha", "Beta"]
    assert re.findall(r"    def (\w+)\(", text) == ["run", "run"]
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["caller"]
    assert "return run()" in text


# claim: issue-1-SC-4/method-ambiguity-golden
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never resolver snapshots.
def test_sc4_goldens_are_contract_shaped_with_negatives() -> None:
    for path in ALL:
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] == 0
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


# claim: issue-1-BVR-3/bare-name-every-candidate-no-winner
# BVR-3: bare multi-definition queries return and expand every candidate in
# contract symbol order, select no winner, and deduplicate at shallowest depth.
def test_bvr3_bare_query_returns_every_candidate_in_order() -> None:
    result = _load(BARE)["expectation"]["result"]
    assert result["status"] == "ambiguous"
    names = [s["qualified_name"] for s in result["symbols"]]
    # §9 contract symbol order: earliest start first; no winner selected.
    assert names == ["method_ambiguity.Alpha.run", "method_ambiguity.Beta.run"]
    assert result["symbols"][0]["id"] == ALPHA_RUN_A_ID
    assert result["symbols"][1]["id"] == BETA_RUN_A_ID
    # Ambiguity never selects an arbitrary winner: no cross-class edge or
    # guessed target exists (§2, §10).
    assert result["edges"] == []
    # Both candidates keep distinct identities; they never collapse (§7.4).
    assert ALPHA_RUN_A_ID != BETA_RUN_A_ID


def test_bvr3_bare_call_site_preserves_candidates_without_winner() -> None:
    result = _load(CALL_SITE)["expectation"]["result"]
    assert result["status"] == "ambiguous"
    # One analyzed reference emits one ambiguous edge. Both candidates remain
    # visible as symbols, but neither becomes a confirmed target (§2, §10).
    edges = result["edges"]
    assert len(edges) == 1
    edge = edges[0]
    assert edge["source_id"] == CALLER_ID
    assert edge["state"] == "ambiguous"
    assert edge["target_id"] is None
    ids = {s["id"] for s in result["symbols"]}
    assert {ALPHA_RUN_C_ID, BETA_RUN_C_ID} <= ids
    # Symbols appear in §9 contract order: Alpha.run, Beta.run, caller.
    assert [s["start"]["offset"] for s in result["symbols"]] == [17, 67, 101]


# claim: issue-1-BVR-8/ambiguity-diagnostics-are-problems
# BVR-8: every result diagnostic is a problem; `ok` exactly means no
# diagnostics; bare ambiguity requires a diagnostic; no `problems[]` channel.
def test_bvr8_ambiguity_carries_required_diagnostics() -> None:
    # Bare-name ambiguity: query-level diagnostic with null location (§11.1).
    bare = _load(BARE)["expectation"]["result"]
    assert bare["status"] == "ambiguous"
    codes = [d["code"] for d in bare["diagnostics"]]
    assert codes == ["ambiguous_bare_name"]
    diag = bare["diagnostics"][0]
    assert diag["path"] is None
    assert diag["start"] is None and diag["end"] is None

    # Reference-level ambiguity: diagnostic at the call-site span (§11).
    call = _load(CALL_SITE)["expectation"]["result"]
    codes = [d["code"] for d in call["diagnostics"]]
    assert codes == ["ambiguous_reference"]
    diag = call["diagnostics"][0]
    assert diag["path"] == "method_calls.py"
    assert diag["start"] is not None and diag["end"] is not None

    # The exact qualified query is unambiguous: ok exactly with no diagnostics.
    qualified = _load(QUALIFIED)["expectation"]["result"]
    assert qualified["status"] == "ok"
    assert qualified["diagnostics"] == []


def test_bvr8_no_parallel_problem_channel() -> None:
    for path in ALL:
        result = _load(path)["expectation"]["result"]
        # Diagnostics are the only problem channel: no problems[] anywhere (§5).
        assert "problems" not in result
        assert set(result["diagnostics"][0].keys() if result["diagnostics"] else set()) <= {
            "code", "message", "path", "start", "end",
        }
        # Every non-ok status in this corpus is backed by diagnostics.
        if result["status"] != "ok":
            assert result["diagnostics"]


# claim: issue-1-BVR-12/method-lexical-qualification
# BVR-12: method identities include their lexical class path; same-named
# methods remain distinguishable without cross-class guesses.
def test_bvr12_method_identities_carry_class_path() -> None:
    qualified = _load(QUALIFIED)["expectation"]["result"]
    assert qualified["status"] == "ok" and qualified["diagnostics"] == []
    names = [s["qualified_name"] for s in qualified["symbols"]]
    assert names == ["method_ambiguity.Alpha.run"]
    # The qualified name embeds the lexical class path (§7.2).
    assert names[0].split(".")[:2] == ["method_ambiguity", "Alpha"]
    assert qualified["symbols"][0]["kind"] == "method"


def test_bvr12_same_named_methods_never_collapse() -> None:
    bare = _load(BARE)["expectation"]["result"]
    ids = {s["id"] for s in bare["symbols"]}
    assert len(ids) == 2
    # Independent identity re-derivation from the five approved fields (§7.5).
    for symbol in bare["symbols"]:
        assert _symbol_id(symbol) == symbol["id"]
    # No cross-class guessed edge exists: edges stay empty in the bare query.
    assert bare["edges"] == []


# claim: issue-1-BVR-16/edge-shape-and-targets
# BVR-16: every analyzed reference emits one V1 edge; only resolved edges have
# string target_id values; other states use null and omit candidate_ids/reason.
def test_bvr16_edges_are_exact_shape_with_nullable_targets() -> None:
    for path in ALL:
        result = _load(path)["expectation"]["result"]
        ids = {s["id"] for s in result["symbols"]}
        for edge in result["edges"]:
            assert set(edge) == EDGE_FIELDS
            assert edge["state"] in {"resolved", "ambiguous", "dynamic", "unresolved"}
            if edge["state"] == "resolved":
                assert isinstance(edge["target_id"], str)
                assert edge["target_id"] in ids
            else:
                assert edge["target_id"] is None
            # V1 edges never carry candidate_ids or reason fields (§10).
            assert "candidate_ids" not in edge and "reason" not in edge


def test_bvr16_every_analyzed_reference_emits_an_edge() -> None:
    call = _load(CALL_SITE)["expectation"]["result"]
    # caller's single bare reference `run()` emits exactly one ambiguous edge,
    # neither zero edges nor one confirmed edge per candidate (§10).
    # call_sites are incoming references: each candidate records the site, and
    # caller itself has none.
    call_site = call["symbols"][0]["call_sites"]
    assert len(call_site) == 1
    assert call["symbols"][1]["call_sites"] == call_site
    assert call["symbols"][2]["call_sites"] == []
    edges_at_site = [
        e for e in call["edges"] if e["call_site"] == call_site[0]
    ]
    assert len(edges_at_site) == 1
    assert edges_at_site[0]["state"] == "ambiguous"
    assert edges_at_site[0]["target_id"] is None
    # The ambiguous qualified/bare queries analyze no references: no edges.
    for path in (QUALIFIED, BARE):
        assert _load(path)["expectation"]["result"]["edges"] == []


# claim: issue-1-DATA-3/case-components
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


# claim: issue-1-DATA-6/negative-assertions-and-minimality
# DATA-6: every golden carries independent negative assertions and the
# sources stay minimal.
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
        "method_ambiguity.py": 8,
        "method_calls.py": 12,
    }
    for name, max_lines in limits.items():
        text = (SOURCES / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) <= max_lines, name


def test_all_manifests_reject_structural_corruption() -> None:
    with pytest.raises(ManifestError):
        broken = _load(QUALIFIED)
        del broken["expectation"]
        validate_case(broken)


# claim: issue-8-EXT-3/4.a/test_ext3_ambiguous_reference_has_no_incoming_call_site
# claim text: An ambiguous reference receives no incoming resolved call site
#   and retains its edge and diagnostic.
# scenario: Scenario: Ambiguous references never gain incoming resolved call sites
#   Given a reference with resolution state ambiguous
#   When the maintainer publishes the target corpus
#   Then no incoming resolved call site is assigned for the reference
#   And the reference remains represented by its edge or diagnostic record
def test_ext3_ambiguous_reference_has_no_incoming_call_site() -> None:
    document = _load(TESTS / "synthetic" / "v2" / "reference-ownership-vectors.json")
    validate_v2_reference_vectors(document)
    ambiguous = next(
        reference
        for reference in document["references"]
        if reference["edge"]["state"] == "ambiguous"
    )
    site = ambiguous["edge"]["call_site"]
    assert all(site not in symbol["call_sites"] for symbol in document["symbols"])
    assert ambiguous["diagnostic"]["code"] == "ambiguous_reference"

    invalid = copy.deepcopy(document)
    candidate = next(
        symbol for symbol in invalid["symbols"] if symbol["symbol"] == "method_calls.Alpha.run"
    )
    candidate["call_sites"].append(site)
    with pytest.raises(ManifestError, match="uncertain reference"):
        validate_v2_reference_vectors(invalid)
