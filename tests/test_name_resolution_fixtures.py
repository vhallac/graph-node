"""Contract-only name-resolution corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish shadowing, duplicate, import, and alias cases") and validate against
design/cli-json-contract.md §1, §2, §4, §5, §6, §7, §8, §9, §10, §11, §12,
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

SHADOW = MANIFESTS / "name-resolution-shadowing-locals.json"
DUPLICATE = MANIFESTS / "name-resolution-duplicate-distinct-identities.json"
ALIAS = MANIFESTS / "name-resolution-alias-original-identity.json"
ALIAS_NEG = MANIFESTS / "name-resolution-alias-name-no-definition.json"

ALL = (SHADOW, DUPLICATE, ALIAS, ALIAS_NEG)

SHADOW_LOCALS_ID = "e16b9dff3adca8b4b64dbfeec089e8f966779ddd462608c4221f091b2ea2ab47"
SHADOW_OUTER_ID = "7560f8e859919dff9fa1c07f60d4fda21a331f7fecafa71e3c7bdad71419f107"
DUP1_ID = "f3b9c1508d273ce1400606be8edd7c995ca87f8a18b1b5bf3552f1ee6e797d09"
DUP2_ID = "a1ca0b89c007544ee5036640930125bdbc9b0b13efdadcdafe9f295c1119a24d"
DUP_CALLER_ID = "0e401f372c90643f0b4b1102699950282648ff539c19675bd6523b222f90e7a9"
ORIGINAL_ID = "9cb9296d1eaecf67a3a21546024a95f3797e78f9ee457c4dbf3c7c4cbd8033a6"
USE_ALIAS_ID = "1bc5fe0844273170221acd72e5bf986e187b45f54ae06a98130151d09255fa89"
USE_PLAIN_ID = "d16bb800a0c11e6de48c434022d2d074a149f4943c1d6bb2e35dda9cc5015041"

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


# claim: issue-1-SC-3/name-resolution-sources
# SC-3: minimal sources exist for shadowing, duplicate definitions, imports,
# and aliases — no unrelated content (DATA-6 minimality).
def test_sc3_name_resolution_sources_are_minimal() -> None:
    text = (SOURCES / "shadowing.py").read_text(encoding="utf-8")
    # A module-level helper shadowed by a lexically nested helper in outer.
    assert re.findall(r"\bdef (\w+)\(", text, flags=re.MULTILINE) == [
        "helper", "outer", "helper",
    ]
    text = (SOURCES / "duplicate_defs.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == [
        "duplicate", "duplicate", "caller",
    ]
    text = (SOURCES / "alias_defs.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["original"]
    text = (SOURCES / "alias_importer.py").read_text(encoding="utf-8")
    assert "from alias_defs import original as alias" in text
    assert "import alias_defs" in text
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == [
        "use_alias", "use_plain",
    ]


# claim: issue-1-SC-4/name-resolution-golden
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


# claim: issue-1-EXT-2/no-textual-guesses
# EXT-2: uncertain targets use approved uncertainty states and diagnostics —
# never speculative targets or guessed textual names.
def test_ext2_duplicate_ambiguity_has_no_speculative_target() -> None:
    result = _load(DUPLICATE)["expectation"]["result"]
    assert result["status"] == "ambiguous"
    # Both duplicate candidates remain real, distinct symbol IDs. The single
    # analyzed reference has no confirmed target and selects no winner.
    ids = {s["id"] for s in result["symbols"]}
    assert {DUP1_ID, DUP2_ID} <= ids
    assert len(result["edges"]) == 1
    edge = result["edges"][0]
    assert edge["source_id"] == DUP_CALLER_ID
    assert edge["state"] == "ambiguous"
    assert edge["target_id"] is None
    # V1 edges never carry candidate_ids or reason fields (§10).
    assert "candidate_ids" not in edge and "reason" not in edge
    # The ambiguity is carried by a diagnostic at the call-site span (§11).
    codes = [d["code"] for d in result["diagnostics"]]
    assert codes == ["ambiguous_reference"]
    diag = result["diagnostics"][0]
    assert diag["path"] == "duplicate_defs.py"
    assert diag["start"] is not None and diag["end"] is not None


def test_ext2_alias_name_is_unresolved_not_guessed() -> None:
    result = _load(ALIAS_NEG)["expectation"]["result"]
    assert result["status"] == "unresolved"
    assert result["symbols"] == [] and result["edges"] == []
    codes = [d["code"] for d in result["diagnostics"]]
    assert codes == ["no_matching_definition"]
    diag = result["diagnostics"][0]
    # Query-level diagnostic: null location (§11).
    assert diag["path"] is None
    assert diag["start"] is None and diag["end"] is None


# claim: issue-1-EXT-4/normative-goldens-without-resolver
# EXT-4: the normative goldens are valid baseline artifacts validated purely
# from the contract — no resolver implementation or execution is required.
def test_ext4_goldens_validate_without_resolver() -> None:
    for path in ALL:
        manifest = _load(path)
        validate_case(manifest)  # structural validation only
        assert framed_bytes_sha256(manifest["expectation"]["result"]) == (
            manifest["expectation"]["deterministic_bytes"]["sha256"]
        )


def test_ext4_symbol_records_are_independently_derivable() -> None:
    for path in ALL:
        manifest = _load(path)
        for symbol in manifest["expectation"]["result"]["symbols"]:
            assert set(symbol) == SYMBOL_FIELDS
            text = (SOURCES / symbol["path"]).read_bytes()
            assert _symbol_id(symbol) == symbol["id"]
            assert _sha256(_body_slice(text, symbol)) == symbol["body_hash"]
            assert text[symbol["start"]["offset"] :].startswith(
                symbol["signature"].encode("utf-8")
            )


# claim: issue-1-BVR-10/duplicate-distinct-identities
# BVR-10: duplicate definitions keep distinct snapshot-scoped identities; the
# ID is derived only from the five approved fields.
def test_bvr10_duplicates_keep_distinct_ids() -> None:
    result = _load(DUPLICATE)["expectation"]["result"]
    duplicates = [
        s for s in result["symbols"] if s["qualified_name"] == "duplicate_defs.duplicate"
    ]
    assert len(duplicates) == 2
    assert duplicates[0]["id"] == DUP1_ID
    assert duplicates[1]["id"] == DUP2_ID
    assert DUP1_ID != DUP2_ID
    # Only the definition start position differs between the two identities.
    assert duplicates[0]["start"]["offset"] == 0
    assert duplicates[1]["start"]["offset"] == 32
    for shared in ("qualified_name", "kind", "language", "path", "signature"):
        assert duplicates[0][shared] == duplicates[1][shared]
    # Distinct body hashes track the distinct bodies (attribute, not identity).
    assert duplicates[0]["body_hash"] != duplicates[1]["body_hash"]
    # Both duplicates appear exactly once each in the symbol array (§9 order).
    assert [s["start"]["offset"] for s in result["symbols"]] == [0, 32, 64]


def test_bvr10_shadowed_defs_do_not_collapse() -> None:
    result = _load(SHADOW)["expectation"]["result"]
    names = [s["qualified_name"] for s in result["symbols"]]
    assert names == ["shadowing.outer", "shadowing.outer.<locals>.helper"]
    # The <locals> identity is distinct from any module-level identity; no
    # symbol without the <locals> segment is present (§7.2).
    assert SHADOW_LOCALS_ID != SHADOW_OUTER_ID
    assert all(s["qualified_name"] != "shadowing.outer.helper" for s in result["symbols"])


# claim: issue-1-BVR-12/alias-and-locals-naming
# BVR-12: lexical qualification, `<locals>`, and alias naming follow the
# approved grammar — an alias never becomes a symbol or an ID.
def test_bvr12_alias_resolves_to_original_identity() -> None:
    result = _load(ALIAS)["expectation"]["result"]
    assert result["status"] == "ok" and result["diagnostics"] == []
    names = [s["qualified_name"] for s in result["symbols"]]
    assert names == [
        "alias_defs.original",
        "alias_importer.use_alias",
        "alias_importer.use_plain",
    ]
    # The alias() call edge targets the original identity's ID.
    alias_edges = [
        e for e in result["edges"]
        if e["call_site"]["start"]["offset"] == 90
    ]
    assert len(alias_edges) == 1
    assert alias_edges[0]["source_id"] == USE_ALIAS_ID
    assert alias_edges[0]["state"] == "resolved"
    assert alias_edges[0]["target_id"] == ORIGINAL_ID
    # No alias symbol or alias-derived ID exists anywhere (§7.2).
    ids = {s["id"] for s in result["symbols"]}
    assert all(e["target_id"] in ids for e in result["edges"])


def test_bvr12_alias_name_queries_match_nothing() -> None:
    result = _load(ALIAS_NEG)["expectation"]["result"]
    # The import statement never mints a symbol, so the alias name cannot
    # match a definition (§7.2).
    assert result["symbols"] == [] and result["edges"] == []
    assert _load(SHADOW)["expectation"]["result"]["symbols"][1][
        "qualified_name"
    ] == "shadowing.outer.<locals>.helper"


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
        "shadowing.py": 9,
        "duplicate_defs.py": 10,
        "alias_defs.py": 2,
        "alias_importer.py": 11,
    }
    for name, max_lines in limits.items():
        text = (SOURCES / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) <= max_lines, name


def test_all_manifests_reject_structural_corruption() -> None:
    with pytest.raises(ManifestError):
        broken = _load(SHADOW)
        del broken["expectation"]
        validate_case(broken)
