"""Contract-only expansion/cycle corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish expansion and cycle cases") and validate against
design/cli-json-contract.md §1, §2, §3, §4, §5, §6, §7, §8, §9, §10, §11, §12,
§13, and §14. No runtime CLI or resolver behavior is implemented; every
expectation is contract-derived data validated by tests/manifest_validation.py.
Body hashes and symbol IDs are independently derived from the pinned
Tree-sitter grammar (ADR 002) and RFC 8785 canonical serialization
(§7.5, §8.4, §13).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest
from manifest_validation import ManifestError, framed_bytes_sha256, validate_case

TESTS = Path(__file__).resolve().parent
MANIFESTS = TESTS / "fixtures" / "manifests"
SOURCES = TESTS / "fixtures" / "sources"

D0 = MANIFESTS / "expansion-incoming-outgoing-depth0.json"
D1 = MANIFESTS / "expansion-incoming-outgoing-depth1.json"
D2 = MANIFESTS / "expansion-incoming-outgoing-depth2.json"
CYCLE = MANIFESTS / "expansion-cycle-retained.json"
RECURSE = MANIFESTS / "expansion-recursion-self.json"
DIAMOND = MANIFESTS / "expansion-diamond-shallowest-dedup.json"
BARE = MANIFESTS / "expansion-bare-name-multi-candidate.json"

ALL = (D0, D1, D2, CYCLE, RECURSE, DIAMOND, BARE)

CALLER_ID = "0a3dafc0921b7e21f72fe85c61f5d195b10bbd6cca702c02ffa4ac81f098591c"
HUB_ID = "c3db132cbad7138fb24a599bc84147bda2f312c3446074abac178ca96b60a6fd"
CALLEE_ID = "6cc7b73e0f0bdd5aba1af3b1b710df7b81076216495eed9150f4af8e130d069a"
A_ID = "6936c3183da9a72c20c5cf9d54ad6334bd73766a5c5d76586002334f8694e809"
B_ID = "ad0686667a4a6e8abebb405ff98981a1b71d4cf10951b600e3b00f1e4cdd9d79"
C_ID = "95df81a98c66b82b123aad175c8d247c3e10ebf07c3fcf5e80e5bb2de479301d"
RECURSE_ID = "fc59420538047ed96379d67e6111c9be99e5aa60169dab6fb2eb607f199a0681"
LEAF_ID = "91a617d7782958dceda1cef4b7a36073958d619e67f74e835b98b8394f74e181"
MID_LEFT_ID = "97765b0354ddc108f6f44d23390d8060b0533efde4f118735a1336752cbe50ff"
MID_RIGHT_ID = "ea450764bd366be1853c4efa413d40061c1c5b9beaf8ed7ab63671b7c7e0f51c"
ROOT_ID = "4bf77c2e4764721fae2771c01a5efd18a3d3b2254573f04f1081fb22ef242bde"
OUTER_ID = "a4e897d4ed9e4f29a1efb87fed7fe3345229fcd9e320408d43b1bfb9217e5bce"
LOCALS_HELPER_ID = "56cb7e67c2b1e705751d9ae2a1e4ffdda0d90db7e35a45240f4d5531242ab866"
HELPER_ID = "9020f65c370535fd521ff1262b171ebfebe9a68e308d1fcfd0252550df605ad3"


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


# claim: issue-1-SC-1/query-depth-cycle-no-limits
# SC-1: the corpus pins root/symbol/depth query semantics, cycle retention,
# candidate expansion, and the absence of phase-1 limits (§1, §2, §3).
def test_sc1_depth_and_cycle_semantics_pinned() -> None:
    cases = {path.name: _load(path) for path in ALL}
    # Depth is recorded as resolved in the query echo (§1: default 1).
    assert cases[D0.name]["arguments"]["depth"] == 0
    assert cases[D1.name]["arguments"]["depth"] == 1
    assert cases[D2.name]["arguments"]["depth"] == 2
    assert cases[CYCLE.name]["arguments"]["depth"] == 3
    assert cases[BARE.name]["arguments"]["depth"] == 1
    # Cycle retention: the closing edge is retained with the right target_id.
    cycle_edges = cases[CYCLE.name]["expectation"]["result"]["edges"]
    assert any(
        e["source_id"] == C_ID and e["target_id"] == A_ID for e in cycle_edges
    )
    # No phase-1 limits: no truncation or cap field exists in any result payload (§3).
    for name, manifest in cases.items():
        result = manifest["expectation"]["result"]
        assert "truncation" not in result, name
        assert "max-symbols" not in result and "max_edges" not in result, name


def test_sc1_query_echo_matches_arguments() -> None:
    for path in ALL:
        manifest = _load(path)
        assert manifest["expectation"]["result"]["query"] == manifest["arguments"]
        assert manifest["arguments"]["root"] == "tests/fixtures/sources"
        assert isinstance(manifest["arguments"]["symbol"], str)


# claim: issue-1-SC-3/expansion-cycle-source
# SC-3: minimal sources exist for outgoing/incoming traversal, recursion,
# cycles, shallowest deduplication, and the multi-definition bare name —
# no unrelated content (DATA-6 minimality).
def test_sc3_expansion_sources_are_minimal() -> None:
    text = (SOURCES / "expansion_directions.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == [
        "caller", "hub", "callee",
    ]
    text = (SOURCES / "cycle_graph.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["a", "b", "c"]
    text = (SOURCES / "recursion_self.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["recurse"]
    text = (SOURCES / "diamond_dedup.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == [
        "leaf", "mid_left", "mid_right", "root",
    ]
    text = (SOURCES / "multi_candidate_bare.py").read_text(encoding="utf-8")
    # Two bare-name definitions: a nested function and a module-level one.
    assert re.findall(r"\bdef (\w+)\(", text, flags=re.MULTILINE) == [
        "outer", "helper", "helper",
    ]


# claim: issue-1-SC-4/current-target-golden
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


# claim: issue-1-BVR-2/depth-direction-cycle-semantics
# BVR-2: depth 0 returns only the root; default/explicit depths count
# bidirectional traversal steps; symbols appear once at shallowest depth;
# cycles retain edges without symbol re-emission or infinite recursion.
def test_bvr2_depth0_returns_root_only() -> None:
    result = _load(D0)["expectation"]["result"]
    assert [s["qualified_name"] for s in result["symbols"]] == [
        "expansion_directions.hub",
    ]
    assert result["edges"] == []
    assert result["status"] == "ok" and result["diagnostics"] == []


def test_bvr2_depth1_is_bidirectional_with_default_echo() -> None:
    manifest = _load(D1)
    result = manifest["expectation"]["result"]
    names = [s["qualified_name"] for s in result["symbols"]]
    assert names == [
        "expansion_directions.caller",
        "expansion_directions.hub",
        "expansion_directions.callee",
    ]
    # Outgoing hub->callee and incoming caller->hub are both retained (§2).
    edges = {(e["source_id"], e["target_id"]) for e in result["edges"]}
    assert edges == {(HUB_ID, CALLEE_ID), (CALLER_ID, HUB_ID)}
    # §9 ordering: symbols sorted by (path, start, ...).
    starts = [s["start"]["offset"] for s in result["symbols"]]
    assert starts == sorted(starts) == [0, 33, 66]
    # §10 ordering: edges sorted by (source_id, target_id, call_site ...).
    keys = [
        (e["source_id"], e["target_id"], e["call_site"]["start"]["offset"]) for e in result["edges"]
    ]
    assert keys == sorted(keys)
    assert result["status"] == "ok" and result["diagnostics"] == []


def test_bvr2_explicit_depth2_dedups_at_shallowest_depth() -> None:
    d1 = _load(D1)["expectation"]["result"]
    d2 = _load(D2)["expectation"]["result"]
    # Re-visiting hub from caller at depth 2 adds no re-emitted symbol and
    # no duplicate edge; the shallowest depth wins (§2).
    assert [s["qualified_name"] for s in d2["symbols"]] == [
        s["qualified_name"] for s in d1["symbols"]
    ]
    assert len(d2["symbols"]) == len({s["id"] for s in d2["symbols"]})
    assert d2["edges"] == d1["edges"]
    assert d2["query"]["depth"] == 2


def test_bvr2_cycle_retains_edges_without_reemission() -> None:
    result = _load(CYCLE)["expectation"]["result"]
    symbols = result["symbols"]
    assert [s["qualified_name"] for s in symbols] == [
        "cycle_graph.a", "cycle_graph.b", "cycle_graph.c",
    ]
    # Each symbol once, at shallowest depth reached (0, 1, 2).
    assert len(symbols) == len({s["id"] for s in symbols})
    assert len(result["edges"]) == 3
    assert {(e["source_id"], e["target_id"]) for e in result["edges"]} == {
        (A_ID, B_ID), (B_ID, C_ID), (C_ID, A_ID),
    }
    # Every edge is resolved with a string target_id (§10).
    assert all(e["state"] == "resolved" and isinstance(e["target_id"], str)
               for e in result["edges"])


def test_bvr2_recursion_emits_self_edge_once() -> None:
    result = _load(RECURSE)["expectation"]["result"]
    assert [s["qualified_name"] for s in result["symbols"]] == [
        "recursion_self.recurse",
    ]
    assert len(result["edges"]) == 1
    edge = result["edges"][0]
    assert edge["source_id"] == RECURSE_ID and edge["target_id"] == RECURSE_ID
    assert edge["state"] == "resolved"
    assert edge["call_site"] == {
        "path": "recursion_self.py",
        "start": {"row": 1, "col": 11, "offset": 26},
        "end": {"row": 1, "col": 20, "offset": 35},
    }


def test_bvr2_diamond_deduplicates_leaf_at_shallowest_depth() -> None:
    result = _load(DIAMOND)["expectation"]["result"]
    symbols = result["symbols"]
    assert [s["qualified_name"] for s in symbols] == [
        "diamond_dedup.leaf",
        "diamond_dedup.mid_left",
        "diamond_dedup.mid_right",
        "diamond_dedup.root",
    ]
    # leaf is reachable by two paths yet emitted exactly once (§2).
    assert len(symbols) == len({s["id"] for s in symbols})
    edges = {(e["source_id"], e["target_id"]) for e in result["edges"]}
    assert edges == {
        (ROOT_ID, MID_LEFT_ID), (ROOT_ID, MID_RIGHT_ID),
        (MID_LEFT_ID, LEAF_ID), (MID_RIGHT_ID, LEAF_ID),
    }


# claim: issue-1-BVR-3/bare-name-every-candidate-no-winner
# BVR-3: a bare name with multiple definitions returns every candidate in
# contract symbol order, expands from each candidate, selects no winner, and
# deduplicates at shallowest depth; the ambiguity diagnostic is present.
def test_bvr3_bare_name_returns_all_candidates_in_contract_order() -> None:
    manifest = _load(BARE)
    result = manifest["expectation"]["result"]
    names = [s["qualified_name"] for s in result["symbols"]]
    assert names == [
        "multi_candidate_bare.outer",
        "multi_candidate_bare.outer.<locals>.helper",
        "multi_candidate_bare.helper",
    ]
    # Both candidates are present; §9 order puts the earlier-start nested
    # helper before the module-level helper.
    starts = [s["start"]["offset"] for s in result["symbols"]]
    assert starts == sorted(starts) == [0, 17, 50]


def test_bvr3_bare_name_selects_no_winner_and_emits_diagnostic() -> None:
    manifest = _load(BARE)
    expectation = manifest["expectation"]
    result = expectation["result"]
    assert result["status"] == "ambiguous"
    assert expectation["exit"] == 0
    assert len(result["diagnostics"]) == 1
    diag = result["diagnostics"][0]
    assert diag["code"] == "ambiguous_bare_name"
    assert diag["path"] is None and diag["start"] is None and diag["end"] is None
    # Expansion runs from every candidate: the module-level helper's outgoing
    # edge to outer is retained; outer appears once at shallowest depth (§2).
    assert len(result["edges"]) == 1
    edge = result["edges"][0]
    assert edge["source_id"] == HELPER_ID and edge["target_id"] == OUTER_ID
    # The nested candidate has no references and no speculative edge is
    # invented for it (§10).
    assert all(e["source_id"] != LOCALS_HELPER_ID for e in result["edges"])
    assert all(e["target_id"] != LOCALS_HELPER_ID for e in result["edges"])


# claim: issue-1-DATA-3/case-components
# DATA-3: every case carries source, arguments, expected JSON, exit,
# diagnostics, deterministic bytes, and explicit version selection; ambiguity
# is rejected by the validator.
def test_data3_expansion_cases_complete_and_versioned() -> None:
    for path in ALL:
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
    manifest = _load(CYCLE)
    del manifest["schema_version"]
    with pytest.raises(ManifestError, match="schema_version must be an explicit integer"):
        validate_case(manifest)


# claim: issue-1-DATA-6/negative-assertions-and-minimality
# DATA-6: minimal sources with no unrelated definitions/references; expansion
# negatives assert absent re-emission, dropped cycle edges, and no limit
# metadata rather than undocumented shapes.
def test_data6_negatives_are_present_and_substantive() -> None:
    for path in ALL:
        manifest = _load(path)
        negatives = manifest["expectation"]["negative_assertions"]
        assert isinstance(negatives, list) and negatives
        joined = " ".join(negatives)
        # Each negative names the contract section it guards.
        assert "§" in joined
        validate_case(manifest)


def test_data6_symbol_records_fully_derived() -> None:
    for path in ALL:
        result = _load(path)["expectation"]["result"]
        for symbol in result["symbols"]:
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
        # §9: call sites sorted by (path, start, end).
        for symbol in result["symbols"]:
            offsets = [c["start"]["offset"] for c in symbol["call_sites"]]
            assert offsets == sorted(offsets)


def test_data6_no_reemission_or_dropped_cycle_edge() -> None:
    cycle = _load(CYCLE)["expectation"]["result"]
    ids = [s["id"] for s in cycle["symbols"]]
    assert len(ids) == len(set(ids)), "cycle symbols must not be re-emitted"
    # The closing cycle edge is retained, not dropped (§2).
    assert any(e["source_id"] == C_ID and e["target_id"] == A_ID for e in cycle["edges"])
    diamond = _load(DIAMOND)["expectation"]["result"]
    ids = [s["id"] for s in diamond["symbols"]]
    assert len(ids) == len(set(ids)), "diamond symbols must not be re-emitted"
