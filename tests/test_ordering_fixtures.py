"""Contract-only edge, diagnostic, and output ordering corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish edge, diagnostic, and output ordering cases") and
.todo/specs/issue-8.feature, and validate against design/cli-json-contract.md
§§2, 5, 9–12, and 17. No runtime CLI or resolver behavior is implemented;
every expectation is contract-derived data validated by
tests/manifest_validation.py. Sort tuples, null-first placements, symbol IDs,
and framed-output bytes are independently re-derived (ADR 002, RFC 8785
§7.5, §9, §10, §11.2, §12).
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
from manifest_validation import (
    ManifestError,
    framed_bytes_sha256,
    validate_case,
    validate_v2_diagnostic_vectors,
)

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
MANIFESTS = FIXTURES / "manifests"
ORDERING = FIXTURES / "sources" / "ordering"
V2_VECTORS = TESTS / "synthetic" / "v2" / "diagnostic-conformance-vectors.json"

GOLDENS = tuple(
    MANIFESTS / f"{name}.json"
    for name in (
        "ordering-null-first",
        "ordering-tie-callsite",
        "ordering-diag-null-first",
    )
)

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


def _loc_key(loc: dict) -> tuple:
    return (loc["row"], loc["col"], loc["offset"])


def _opt(value, mapped, null):
    """Contract null-first comparator component: null sorts before any value."""
    return (0, null) if value is None else (1, mapped(value))


def _sym_key(s: dict) -> tuple:
    """§9 symbol tuple (path, start, qualified_name, kind, id)."""
    return (s["path"], _loc_key(s["start"]), s["qualified_name"], s["kind"], s["id"])


def _cs_key(c: dict) -> tuple:
    """§9 call-site tuple (path, start, end)."""
    return (c["path"], _loc_key(c["start"]), _loc_key(c["end"]))


def _edge_key(e: dict) -> tuple:
    """§10 edge tuple with null target_id values sorting before strings."""
    return (
        e["source_id"],
        _opt(e["target_id"], str, ""),
        e["call_site"]["path"],
        _loc_key(e["call_site"]["start"]),
        _loc_key(e["call_site"]["end"]),
        e["state"],
    )


def _diag_key(d: dict) -> tuple:
    """§11.2 diagnostic tuple with null locations sorting first."""
    return (
        _opt(d["path"], str, ""),
        _opt(d["start"], _loc_key, (0, 0, 0)),
        _opt(d["end"], _loc_key, (0, 0, 0)),
        d["code"],
        d["message"],
    )


# claim: issue-1-SC-4/ordering-goldens
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never snapshots.
def test_sc4_ordering_goldens_are_contract_shaped() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] == 0
        assert expectation["error"] is None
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
        assert result["query"] == {
            "root": manifest["arguments"]["root"],
            "symbol": manifest["arguments"]["symbol"],
            "depth": manifest["arguments"]["depth"],
        }
        assert manifest["arguments"]["root"] == "tests/fixtures/sources/ordering"
        for symbol in result["symbols"]:
            assert set(symbol) == SYMBOL_FIELDS
        for edge in result["edges"]:
            assert set(edge) == EDGE_FIELDS


# claim: issue-1-BVR-5/deterministic-contract-bytes
# BVR-5: identical snapshots/arguments/pinned versions produce byte-identical
# JSON with defined ordering and no timestamps/absolute paths. Runtime
# repeat-invocation execution is a downstream exclusion; this vector pins the
# independently derived bytes.
def test_bvr5_deterministic_bytes_no_timestamps_no_absolute_paths() -> None:
    forbidden = ("timestamp", "generated_at", "created_at", "truncation")
    for path in GOLDENS:
        manifest = _load(path)
        result = manifest["expectation"]["result"]
        assert (
            manifest["expectation"]["deterministic_bytes"]["sha256"] == framed_bytes_sha256(result)
        )
        text = json.dumps(result)
        for word in forbidden:
            assert word not in text
        # every emitted path is repository-relative: no absolute-path prefix
        assert '"root": "/' not in text
        assert '"path": "/' not in text
        for symbol in result["symbols"]:
            assert not symbol["path"].startswith("/")
        for assertion in manifest["expectation"]["negative_assertions"]:
            if "repeated identical invocations" in assertion:
                assert "downstream" in assertion
                break
        else:
            raise AssertionError("each golden records the runtime repeat-invocation exclusion")


# claim: issue-1-BVR-6/compact-utf8-single-lf
# BVR-6: compact UTF-8 JSON, Unicode-code-point key sorting, exactly one
# trailing LF; a whitespace or key-order difference changes the bytes.
def test_bvr6_compact_utf8_key_sorted_single_lf() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        result = manifest["expectation"]["result"]
        expected = manifest["expectation"]["deterministic_bytes"]["sha256"]
        assert expected == framed_bytes_sha256(result)
        # negative: insignificant whitespace produces different framing bytes
        spaced = json.dumps(result, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        assert hashlib.sha256(spaced.encode()).hexdigest() != expected
        # compact, code-point-sorted keys with exactly one trailing LF reproduce it
        compact = (
            json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
        )
        assert hashlib.sha256(compact.encode()).hexdigest() == expected


# claim: issue-1-BVR-15/ordering-tuples-total
# BVR-15: symbol IDs are lowercase SHA-256 over the specified canonical array;
# symbol/call-site ordering and tie-breaks are total.
def test_bvr15_symbol_and_callsite_ordering_total() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        result = manifest["expectation"]["result"]
        symbols = result["symbols"]
        assert [_sym_key(s) for s in symbols] == sorted(_sym_key(s) for s in symbols)
        for symbol in symbols:
            assert symbol["id"] == symbol["id"].lower() and len(symbol["id"]) == 64
            identity = [
                symbol["language"],
                symbol["qualified_name"],
                symbol["kind"],
                symbol["path"],
                symbol["start"],
            ]
            canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
            assert symbol["id"] == hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            sites = symbol["call_sites"]
            assert [_cs_key(c) for c in sites] == sorted(_cs_key(c) for c in sites)
    # the alpha/beta bare-name golden demonstrates the path-first prefix: both
    # candidates start at (row 0, col 0) and are separated by path
    diag = _load(MANIFESTS / "ordering-diag-null-first.json")["expectation"]["result"]
    assert diag["symbols"][0]["path"] == "alpha.py"
    assert diag["symbols"][1]["path"] == "beta.py"
    assert diag["symbols"][0]["start"] == diag["symbols"][1]["start"]


# claim: issue-1-BVR-17/edge-null-first-and-ties
# BVR-17: edges sort by source_id, target_id with null first, call-site range,
# state, then canonical record bytes.
def test_bvr17_edge_null_first_and_tied_prefix() -> None:
    null_first = _load(MANIFESTS / "ordering-null-first.json")["expectation"]["result"]
    unresolved, resolved = null_first["edges"]
    assert unresolved["target_id"] is None and resolved["target_id"] is not None
    # A null target_id sorts first even though the resolved call site is earlier.
    assert _loc_key(unresolved["call_site"]["start"]) > _loc_key(resolved["call_site"]["start"])
    assert [_edge_key(e) for e in null_first["edges"]] == sorted(
        _edge_key(e) for e in null_first["edges"]
    )
    tied = _load(MANIFESTS / "ordering-tie-callsite.json")["expectation"]["result"]
    e_a, e_b = tied["edges"]
    assert e_a["source_id"] == e_b["source_id"] and e_a["target_id"] == e_b["target_id"]
    assert _loc_key(e_a["call_site"]["start"]) < _loc_key(e_b["call_site"]["start"])
    assert [_edge_key(e) for e in tied["edges"]] == sorted(_edge_key(e) for e in tied["edges"])


# claim: issue-1-BVR-18/diagnostic-location-forms
# BVR-18: query-level null locations, unsupported-file paths with null spans,
# and syntax or reference source spans; usage/operational errors stay out of
# result diagnostics.
def test_bvr18_diagnostic_location_forms() -> None:
    # query-level: null path/start/end (§11.1)
    diag = _load(MANIFESTS / "ordering-diag-null-first.json")["expectation"]["result"]
    ambiguous = next(d for d in diag["diagnostics"] if d["code"] == "ambiguous_bare_name")
    assert ambiguous["path"] is None and ambiguous["start"] is None and ambiguous["end"] is None
    # reference span: path + exact call-site span
    null_first = _load(MANIFESTS / "ordering-null-first.json")["expectation"]["result"]
    ref = null_first["diagnostics"][0]
    assert ref["path"] == "null_first.py" and ref["start"] is not None and ref["end"] is not None
    assert ref["start"] == null_first["edges"][0]["call_site"]["start"]
    # syntax span: pinned-grammar ERROR node span (unit-010 golden)
    syntax = _load(MANIFESTS / "syntax-error-incomplete.json")["expectation"]["result"]
    syn = syntax["diagnostics"][0]
    assert syn["path"] == "syntax_broken.py" and syn["start"] is not None and syn["end"] is not None
    # usage/operational error documents never appear as result diagnostics
    for name in ("usage-unknown-switch-exit2", "operational-root-unreadable-exit1"):
        manifest = _load(MANIFESTS / f"{name}.json")
        if manifest["expectation"].get("result") is not None:
            assert manifest["expectation"]["result"]["diagnostics"] == []


# claim: issue-1-BVR-19/diagnostic-sort-null-first
# BVR-19: diagnostics sort by path/start/end/code/message with null first and
# canonical-record tie-breaks.
def test_bvr19_diagnostic_null_location_first() -> None:
    diag = _load(MANIFESTS / "ordering-diag-null-first.json")["expectation"]["result"]
    first, second = diag["diagnostics"]
    assert first["path"] is None and second["path"] == "alpha.py"
    assert [_diag_key(d) for d in diag["diagnostics"]] == sorted(
        _diag_key(d) for d in diag["diagnostics"]
    )
    null_first = _load(MANIFESTS / "ordering-null-first.json")["expectation"]["result"]
    assert [_diag_key(d) for d in null_first["diagnostics"]] == sorted(
        _diag_key(d) for d in null_first["diagnostics"]
    )


# claim: issue-1-DATA-4/diagnostic-fields-and-null-forms
# DATA-4: diagnostic data is exactly code, message, path, start, end,
# including approved null forms.
def test_bvr_data4_diagnostic_fields_exact() -> None:
    for path in GOLDENS:
        result = _load(path)["expectation"]["result"]
        for diagnostic in result["diagnostics"]:
            assert set(diagnostic) == DIAG_FIELDS
            assert isinstance(diagnostic["code"], str) and diagnostic["code"]
            assert isinstance(diagnostic["message"], str) and diagnostic["message"]
    # approved null forms: query-level all-null; spanned path + start + end
    diag = _load(MANIFESTS / "ordering-diag-null-first.json")["expectation"]["result"]
    assert {d["path"] is None for d in diag["diagnostics"]} == {True, False}
    for d in diag["diagnostics"]:
        assert (d["path"] is None) == (d["start"] is None) == (d["end"] is None)


# claim: issue-8-BR-6/Q2-A/test_br6_non_normative_diagnostic_ties_have_no_required_order
# claim text: Message is excluded from normative diagnostic sort keys; locations
#   order by explicit null-first (row, col, offset) position tuples, discriminated
#   by multi-row and multi-column vectors; non-normative ties have no required
#   cross-implementation order.
# scenario: Scenario: Non-normative diagnostic ties have no cross-implementation order
#   Given diagnostics differ only in non-normative fields including message
#   When diagnostics are ordered for contract conformance
#   Then message is excluded from normative diagnostic sort keys
#   And the diagnostics form a contract-equivalent tie class
#   And no cross-implementation order requirement applies within the tie class
def test_br6_non_normative_diagnostic_ties_have_no_required_order() -> None:
    document = _load(V2_VECTORS)
    validate_v2_diagnostic_vectors(document)
    tie = document["tie_classes"][0]
    assert tie["sort_key"] == ["path", "start", "end", "code"]
    assert tie["required_order"] is False
    first, second = tie["diagnostics"]
    assert first["message"] != second["message"]
    assert first["explanation"] != second["explanation"]
    for field in ("code", "path", "start", "end"):
        assert first[field] == second[field]

    reversed_document = copy.deepcopy(document)
    reversed_document["tie_classes"][0]["diagnostics"].reverse()
    validate_v2_diagnostic_vectors(reversed_document)

    invalid = copy.deepcopy(document)
    invalid["tie_classes"][0]["sort_key"].append("message")
    with pytest.raises(ManifestError, match="exclude message"):
        validate_v2_diagnostic_vectors(invalid)
    invalid = copy.deepcopy(document)
    invalid["tie_classes"][0]["required_order"] = True
    with pytest.raises(ManifestError, match="cross-implementation order"):
        validate_v2_diagnostic_vectors(invalid)

    # Positional (row, col, offset) ordering is discriminated by vectors whose
    # positions would sort differently under lexicographic JSON-key comparison
    # (multi-digit rows and columns).
    cases = {case["name"]: case for case in document["equivalence_cases"]}
    for name in ("multi-row-ordering", "multi-column-ordering"):
        assert name in cases
        left_starts = [d["start"] for d in cases[name]["left"]["diagnostics"]]
        assert left_starts == sorted(
            left_starts, key=lambda p: (p["row"], p["col"], p["offset"])
        )

    reversed_rows = copy.deepcopy(document)
    row_case = next(
        case for case in reversed_rows["equivalence_cases"] if case["name"] == "multi-row-ordering"
    )
    row_case["left"]["diagnostics"].reverse()
    with pytest.raises(ManifestError, match="normative diagnostic ordering"):
        validate_v2_diagnostic_vectors(reversed_rows)
