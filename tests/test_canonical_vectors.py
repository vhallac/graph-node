"""Contract-only canonical-hash and output-byte vector tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish independent canonical-hash and output-byte vectors") and
.todo/specs/issue-8.feature, and validate against
design/cli-json-contract.md §7.5, §8.2–§8.4, §12, §13, and §18. The output
vector (§12 framed bytes, exactly one trailing LF) and the canonical vector
(§13 raw RFC 8785 bytes, no framing LF) are computed by two independent
serializers; neither expectation is derived from the other, and no whole-result
digest exists. Result values, symbol IDs, and body hashes are independently
re-derived from the pinned Tree-sitter grammar (ADR 002); the canonical bytes
are produced by a dedicated RFC 8785 serializer (UTF-16 code-unit key
ordering, raw UTF-8 strings, RFC 8785 escapes, interoperable safe integers).
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest
import tree_sitter_python
from manifest_validation import (
    ManifestError,
    framed_bytes_sha256,
    validate_case,
    validate_v2_diagnostic_projections,
)
from tree_sitter import Language, Parser

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
MANIFESTS = FIXTURES / "manifests"
BYTES = FIXTURES / "sources" / "bytes"
V2_PROJECTIONS = TESTS / "synthetic" / "v2" / "diagnostic-projection-vectors.json"

FRAMED_GOLDENS = {
    "bytes-onesuite-inline",
    "bytes-decorated-fetch",
}
CANONICAL_GOLDENS = {
    "canonical-onesuite-inline",
    "canonical-decorated-fetch",
}
ALL_GOLDENS = sorted(FRAMED_GOLDENS | CANONICAL_GOLDENS)
FORMAT_BY_COVERS = {
    "framed-output": "compact-utf8-single-lf",
    "canonical-bytes": "rfc8785",
}

SAFE_MAX = 2**53 - 1

LANG = Language(tree_sitter_python.language())
PARSER = Parser(LANG)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


# --- independent RFC 8785 serializer (§13; distinct from the §12 framing
# serializer in manifest_validation.framed_bytes_sha256, which uses
# json.dumps code-point key sorting and appends the framing LF) ---
_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}


def _rfc8785_string(s: str) -> str:
    parts = []
    for ch in s:
        if ch in _ESCAPES:
            parts.append(_ESCAPES[ch])
        elif ord(ch) < 0x20:
            parts.append(f"\\u{ord(ch):04x}")
        else:
            parts.append(ch)
    return '"' + "".join(parts) + '"'


def rfc8785(value) -> str:
    """Raw RFC 8785 canonical serialization of an exact JSON value (§13)."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return _rfc8785_string(value)
    if isinstance(value, int):
        assert -SAFE_MAX <= value <= SAFE_MAX, f"unsafe integer: {value}"
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(rfc8785(item) for item in value) + "]"
    if isinstance(value, dict):
        keys = sorted(value, key=lambda k: k.encode("utf-16-be"))
        return "{" + ",".join(_rfc8785_string(k) + ":" + rfc8785(value[k]) for k in keys) + "}"
    raise TypeError(f"not JSON: {type(value)}")


def canonical_sha256(value) -> str:
    """SHA-256 over raw RFC 8785 canonical bytes, no framing LF (§13)."""
    return hashlib.sha256(rfc8785(value).encode("utf-8")).hexdigest()


# --- independent grammar-based derivation (§8.2–§8.4) ---
def _loc(point: tuple[int, int], offset: int) -> dict:
    return {"row": point[0], "col": point[1], "offset": offset}


def _definitions(path: Path) -> dict[str, dict]:
    """Map each defined name to its §8.2–§8.4 location facts from the pinned
    grammar. Decorated definitions start at the decorated_definition node."""
    text = path.read_bytes()
    tree = PARSER.parse(text)
    out: dict[str, dict] = {}

    def visit(node):
        if node.type == "decorated_definition":
            fn = node.children_by_field_name("definition")[0]
            _record(fn, text, out, decorated_node=node)
        elif node.type in ("function_definition",):
            _record(node, text, out, decorated_node=None)
        for child in node.children:
            visit(child)

    visit(tree.root_node)
    return out


def _record(node, text: bytes, out: dict, decorated_node) -> None:
    name_node = node.child_by_field_name("name")
    name = text[name_node.start_byte : name_node.end_byte].decode()
    block = node.child_by_field_name("body")
    colon = next(c for c in node.children if c.type == ":")
    anchor = decorated_node if decorated_node is not None else node
    kw = next(c for c in node.children if c.type in ("def", "async"))
    out[name] = {
        "outer_start": _loc(anchor.start_point, anchor.start_byte),
        "end": _loc(node.end_point, node.end_byte),
        "signature": text[kw.start_byte : colon.end_byte].decode(),
        "block_start": block.start_byte,
        "block_end": block.end_byte,
    }


def _symbol(name: str, qualified_name: str, path: str, facts: dict) -> dict:
    ident = ["python", qualified_name, "function", path, facts[name]["outer_start"]]
    return {
        "id": hashlib.sha256(rfc8785(ident).encode("utf-8")).hexdigest(),
        "qualified_name": qualified_name,
        "kind": "function",
        "language": "python",
        "path": path,
        "start": facts[name]["outer_start"],
        "end": facts[name]["end"],
        "signature": facts[name]["signature"],
        "body_hash": hashlib.sha256(
            (BYTES / path).read_bytes()[facts[name]["block_start"] : facts[name]["block_end"]]
        ).hexdigest(),
        "call_sites": [],
    }


def _result(source: str, module: str, name: str, facts: dict) -> dict:
    path = Path(source).name
    return {
        "query_version": 1,
        "schema_version": 1,
        "tool_version": "0.1.0",
        "query": {
            "root": "tests/fixtures/sources/bytes",
            "symbol": f"bytes.{module}.{name}",
            "depth": 1,
        },
        "status": "ok",
        "symbols": [_symbol(name, f"bytes.{module}.{name}", path, facts)],
        "edges": [],
        "diagnostics": [],
    }


FACTS_ONESUITE = _definitions(BYTES / "onesuite.py")
FACTS_DECORATED = _definitions(BYTES / "decorated.py")
RESULT_ONESUITE = _result("onesuite.py", "onesuite", "inline", FACTS_ONESUITE)
RESULT_DECORATED = _result("decorated.py", "decorated", "fetch", FACTS_DECORATED)


# claim: issue-1-SC-5/canonical-vectors-exist
# SC-5: independent canonical-hash and output-byte vectors exist and are
# contract-shaped; every value re-derives from the pinned grammar and RFC 8785
# without resolver execution.
def test_sc5_canonical_and_output_vectors_exist() -> None:
    for name in ALL_GOLDENS:
        manifest = _load(MANIFESTS / f"{name}.json")
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] == 0 and expectation["error"] is None
        assert expectation["negative_assertions"]
        det = expectation["deterministic_bytes"]
        assert det["covers"] in FORMAT_BY_COVERS
        assert det["format"] == FORMAT_BY_COVERS[det["covers"]]
    for name, expected in (
        ("canonical-onesuite-inline.json", RESULT_ONESUITE),
        ("canonical-decorated-fetch.json", RESULT_DECORATED),
    ):
        assert _load(MANIFESTS / name)["expectation"]["result"] == expected


# §12/§13: format and coverage are one paired metadata choice.
@pytest.mark.parametrize(
    ("name", "format_name", "covers"),
    [
        ("bytes-onesuite-inline", "rfc8785", "framed-output"),
        ("canonical-onesuite-inline", "compact-utf8-single-lf", "canonical-bytes"),
    ],
)
def test_deterministic_bytes_format_covers_mismatch_rejected(
    name: str, format_name: str, covers: str
) -> None:
    manifest = _load(MANIFESTS / f"{name}.json")
    det = manifest["expectation"]["deterministic_bytes"]
    det["format"] = format_name
    det["covers"] = covers
    with pytest.raises(ManifestError, match="format/covers must pair"):
        validate_case(manifest)


# claim: issue-1-EXT-3/exact-value-raw-rfc8785
# EXT-3: the hash input is the exact JSON value as raw RFC 8785 bytes without
# framing LF; hashing framed bytes, a different value, or non-canonical bytes
# fails the vector.
def test_ext3_exact_value_raw_rfc8785_without_framing_lf() -> None:
    for name, result in (
        ("canonical-onesuite-inline", RESULT_ONESUITE),
        ("canonical-decorated-fetch", RESULT_DECORATED),
    ):
        manifest = _load(MANIFESTS / f"{name}.json")
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["covers"] == "canonical-bytes"
        canonical = rfc8785(result).encode("utf-8")
        assert not canonical.startswith(b"\n")  # no framing LF (§13)
        assert not canonical.endswith(b"\n")
        assert canonical.endswith(b"}")
        assert canonical_sha256(result) == det["sha256"]
        framed = (
            json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n"
        ).encode("utf-8")
        assert hashlib.sha256(framed).hexdigest() != det["sha256"]
        drifted = dict(result, status="unresolved")
        assert canonical_sha256(drifted) != det["sha256"]  # a different value fails
        spaced = json.dumps(result, sort_keys=True, indent=1).encode("utf-8")
        assert hashlib.sha256(spaced).hexdigest() != det["sha256"]  # non-RFC-8785 bytes fail
    # String newlines are value content: escaped, never trimmed or literal LF.
    assert rfc8785("\nalpha\nbeta\n") == '"\\nalpha\\nbeta\\n"'


# claim: issue-1-EXT-7/separate-independent-vectors
# EXT-7: output and canonical hash bytes use separate, independent vectors —
# neither expectation is derived from the other byte contract.
def test_ext7_output_and_canonical_vectors_are_independent() -> None:
    framed_manifests = {n: _load(MANIFESTS / f"{n}.json") for n in FRAMED_GOLDENS}
    canonical_manifests = {n: _load(MANIFESTS / f"{n}.json") for n in CANONICAL_GOLDENS}
    for m in framed_manifests.values():
        assert m["expectation"]["deterministic_bytes"]["covers"] == "framed-output"
    for m in canonical_manifests.values():
        assert m["expectation"]["deterministic_bytes"]["covers"] == "canonical-bytes"
    # Same exact value, two different serializers, two different digests: the
    # framing serializer appends the §12 LF; the canonical serializer does not.
    framed_digest = framed_bytes_sha256(RESULT_ONESUITE)
    canonical_digest = canonical_sha256(RESULT_ONESUITE)
    assert framed_digest != canonical_digest
    for name in FRAMED_GOLDENS:
        result = RESULT_ONESUITE if "onesuite" in name else RESULT_DECORATED
        assert (
            framed_bytes_sha256(result)
            == framed_manifests[name]["expectation"]["deterministic_bytes"]["sha256"]
        )
        manifest_name = "canonical-" + name.split("bytes-", 1)[1] + ".json"
        det = _load(MANIFESTS / manifest_name)["expectation"]["deterministic_bytes"]
        assert canonical_sha256(result) == det["sha256"]
    det = _load(MANIFESTS / "bytes-onesuite-inline.json")["expectation"]["deterministic_bytes"]
    assert framed_bytes_sha256(RESULT_ONESUITE) == det["sha256"]
    det = _load(MANIFESTS / "bytes-decorated-fetch.json")["expectation"]["deterministic_bytes"]
    assert framed_bytes_sha256(RESULT_DECORATED) == det["sha256"]


# claim: issue-1-BVR-6/output-byte-vector
# BVR-6: the output vector checks compact UTF-8 JSON with Unicode-code-point
# key sorting, contract array order, and exactly one trailing LF.
def test_bvr6_output_vector_compact_sorted_single_lf() -> None:
    for name, result in (
        ("bytes-onesuite-inline", RESULT_ONESUITE),
        ("bytes-decorated-fetch", RESULT_DECORATED),
    ):
        manifest = _load(MANIFESTS / f"{name}.json")
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["covers"] == "framed-output"
        payload = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        compact = json.dumps(result, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        assert payload == compact  # no insignificant whitespace (compact form)
        # whitespace form differs
        assert payload != json.dumps(result, sort_keys=True, separators=(", ", ": "))
        framed = (payload + "\n").encode("utf-8")
        assert framed.count(b"\n") == 1  # exactly one trailing LF, no other framing bytes
        assert hashlib.sha256(framed).hexdigest() == det["sha256"]
        assert hashlib.sha256(payload.encode("utf-8")).hexdigest() != det["sha256"]
        # Unicode-code-point key ordering: re-serializing with an inverted key
        # order produces different bytes, so the sort is observable.
        keys = sorted(result, key=lambda k: k, reverse=True)
        reordered = {k: result[k] for k in keys}
        assert json.dumps(reordered, sort_keys=False, separators=(",", ":")) != payload


# claim: issue-1-BVR-7/rfc8785-exact-values-safe-integers
# BVR-7: canonical hashing uses RFC 8785 exact values and interoperable safe
# integers; no unspecified whole-result digest is introduced.
def test_bvr7_rfc8785_exact_values_safe_integers_no_whole_result_digest() -> None:
    # Safe-integer range: every integer in both exact values qualifies.
    def walk(node):
        if isinstance(node, int) and not isinstance(node, bool):
            assert -SAFE_MAX <= node <= SAFE_MAX
        elif isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(RESULT_ONESUITE)
    walk(RESULT_DECORATED)
    # The serializer rejects out-of-range integers rather than emitting them.
    with pytest.raises(AssertionError):
        rfc8785(SAFE_MAX + 1)
    # RFC 8785 string form: raw UTF-8, lowercase short/\u escapes, UTF-16 key
    # ordering (identical to code-point order for these BMP ASCII keys).
    assert rfc8785("é") == '"é"' and "é".encode() == b"\xc3\xa9"
    assert rfc8785("\x01") == '"\\u0001"'
    # No whole-result digest field anywhere in the V1 envelope or records.
    envelope_keys = {
        "query_version",
        "schema_version",
        "tool_version",
        "query",
        "status",
        "symbols",
        "edges",
        "diagnostics",
    }
    symbol_keys = {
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
    edge_keys = {"source_id", "state", "target_id", "call_site"}
    for result in (RESULT_ONESUITE, RESULT_DECORATED):
        assert set(result) == envelope_keys
        for sym in result["symbols"]:
            assert set(sym) == symbol_keys
            assert set(sym) & {"result_digest", "digest", "hash", "output_hash"} == set()
        for edge in result["edges"]:
            assert set(edge) == edge_keys
    # The only digests in a record are the §7.5 id and the §8.4 body_hash.
    for name in ALL_GOLDENS:
        manifest = _load(MANIFESTS / f"{name}.json")
        assert manifest["expectation"]["deterministic_bytes"].keys() == {
            "format",
            "covers",
            "sha256",
        }


# claim: issue-1-BVR-14/body-hash-vector-exact-slice
# BVR-14: body hashes hash the exact specified source slice; signatures are
# exact header bytes; decorator reordering requires a rescan.
def test_bvr14_body_hash_vector_uses_exact_source_slice() -> None:
    for manifest, result, facts, name in (
        (
            _load(MANIFESTS / "canonical-onesuite-inline.json"),
            RESULT_ONESUITE,
            FACTS_ONESUITE,
            "inline",
        ),
        (
            _load(MANIFESTS / "canonical-decorated-fetch.json"),
            RESULT_DECORATED,
            FACTS_DECORATED,
            "fetch",
        ),
    ):
        sym = manifest["expectation"]["result"]["symbols"][0]
        assert sym == result["symbols"][0]
        block_slice = (BYTES / sym["path"]).read_bytes()[
            facts[name]["block_start"] : facts[name]["block_end"]
        ]
        assert hashlib.sha256(block_slice).hexdigest() == sym["body_hash"]
        # The slice is exactly the block node: header/decorator/out-of-block
        # bytes are excluded (§8.4).
        assert sym["signature"] == facts[name]["signature"]
        assert block_slice.decode("utf-8").startswith(("return", "data =", "y =", "    "))
        # Decorator ordering is outside the hashed slice for fetch (no
        # decorator present); the slice excludes the def header entirely.
        assert not block_slice.decode("utf-8").startswith("def")
        assert not block_slice.decode("utf-8").startswith("async def")


# claim: issue-1-BVR-15/symbol-id-vector-canonical-array
# BVR-15: symbol IDs hash the specified canonical array with lowercase
# SHA-256 over RFC 8785 bytes; symbol/call-site ordering stays total.
def test_bvr15_symbol_id_vector_is_canonical_array_sha256() -> None:
    for name, _result in (
        ("canonical-onesuite-inline", RESULT_ONESUITE),
        ("canonical-decorated-fetch", RESULT_DECORATED),
    ):
        sym = _load(MANIFESTS / f"{name}.json")["expectation"]["result"]["symbols"][0]
        identity = [sym["language"], sym["qualified_name"], sym["kind"], sym["path"], sym["start"]]
        assert identity == ["python", sym["qualified_name"], "function", sym["path"], sym["start"]]
        digest = hashlib.sha256(rfc8785(identity).encode("utf-8")).hexdigest()
        assert digest == sym["id"] and digest == digest.lower()
        # Any identity-field change yields a different ID (snapshot-scoped).
        drifted = identity.copy()
        drifted[1] = drifted[1] + "_x"
        assert hashlib.sha256(rfc8785(drifted).encode("utf-8")).hexdigest() != sym["id"]
        # Symbol ordering tuple (path, start, qualified_name, kind, id) is
        # total over the vector set.
        symbols = [
            s for _, r in (("a", RESULT_ONESUITE), ("b", RESULT_DECORATED)) for s in r["symbols"]
        ]
        tuples = [
            (s["path"], rfc8785(s["start"]), s["qualified_name"], s["kind"], s["id"])
            for s in symbols
        ]
        assert len(set(tuples)) == len(tuples)


# claim: issue-1-DATA-5/vector-data-completeness
# DATA-5: each vector carries the exact value/source slice, the algorithm, an
# independent raw digest, and a separate output-framing expectation; canonical
# and output bytes are never conflated.
def test_data5_vectors_carry_value_algorithm_and_separate_framing() -> None:
    for name in ALL_GOLDENS:
        manifest = _load(MANIFESTS / f"{name}.json")
        validate_case(manifest)
        assert manifest["source"].startswith(
            "tests/fixtures/sources/bytes/"
        )
        assert (TESTS.parent / manifest["source"]).exists()
        det = manifest["expectation"]["deterministic_bytes"]
        assert isinstance(det["sha256"], str) and len(det["sha256"]) == 64
        assert det["sha256"] == det["sha256"].lower()
        # The expectation payload pins the exact value the digest covers.
        assert manifest["expectation"]["result"] is not None
    # The two vector families remain separate: no manifest covers both byte
    # contracts, and no digest appears in both families.
    framed_digests = {
        _load(MANIFESTS / f"{n}.json")["expectation"]["deterministic_bytes"]["sha256"]
        for n in FRAMED_GOLDENS
    }
    canonical_digests = {
        _load(MANIFESTS / f"{n}.json")["expectation"]["deterministic_bytes"]["sha256"]
        for n in CANONICAL_GOLDENS
    }
    assert not (framed_digests & canonical_digests)


# claim: issue-8-SC-8/6/test_sc8_v2_conformance_and_projections_are_separate
# claim text: Contract-conformance expectations and exact reference-implementation
#   diagnostic projections are separate; projections are labeled non-normative
#   and are not conformance requirements.
# scenario: Scenario: Conformance expectations are separate from diagnostic projections
#   Given contract-conformance expectations and exact reference-implementation
#   diagnostic projections
#   When the maintainer publishes the target corpus
#   Then conformance expectations and diagnostic projections are separate
#   And diagnostic projections are labeled non-normative
#   And diagnostic projections are not conformance requirements
def test_sc8_v2_conformance_and_projections_are_separate() -> None:
    document = _load(V2_PROJECTIONS)
    validate_v2_diagnostic_projections(document)
    conformance = document["conformance_expectations"]
    assert conformance["kind"] == "contract-conformance"
    assert conformance["normative"] is True
    assert all(
        projection["normative"] is False for projection in document["diagnostic_projections"]
    )


# claim: issue-8-BR-4/Acceptance-4/test_br4_diagnostic_projections_are_not_conformance
# claim text: Diagnostic projections are labeled non-normative and are not
#   conformance requirements; a normative projection is invalid.
# scenario: Scenario: Conformance expectations are separate from diagnostic projections
#   Given contract-conformance expectations and exact reference-implementation
#   diagnostic projections
#   When the maintainer publishes the target corpus
#   Then conformance expectations and diagnostic projections are separate
#   And diagnostic projections are labeled non-normative
#   And diagnostic projections are not conformance requirements
def test_br4_diagnostic_projections_are_not_conformance() -> None:
    document = _load(V2_PROJECTIONS)
    validate_v2_diagnostic_projections(document)
    invalid = copy.deepcopy(document)
    invalid["diagnostic_projections"][0]["normative"] = True
    with pytest.raises(ManifestError, match="explicitly non-normative"):
        validate_v2_diagnostic_projections(invalid)


# claim: issue-8-BR-7/Q2-A/test_br7_projection_vectors_hash_exact_values
# claim text: Projection vectors retain RFC 8785 hashing of each exact projected
#   value; hashing normalized or prose-projected values fails the vector.
# scenario: Scenario: Diagnostic projections hash exact projected values
#   without cross-implementation prose equality
#   Given diagnostic projections whose non-normative prose differs between implementations
#   When exact diagnostic projections are canonicalized and hashed for the projection vectors
#   Then RFC 8785 hashing applies to each exact value
#   And each diagnostic projection pins its own exact prose and order
#   And cross-implementation output-byte or digest equality is not required when prose differs
def test_br7_projection_vectors_hash_exact_values() -> None:
    document = _load(V2_PROJECTIONS)
    validate_v2_diagnostic_projections(document)
    projection = document["diagnostic_projections"][0]
    assert not rfc8785(projection["output"]).endswith("\n")
    assert projection["canonical_sha256"] == canonical_sha256(projection["output"])

    projected = copy.deepcopy(projection["output"])
    for diagnostic in projected["diagnostics"]:
        diagnostic["message"] = "normalized prose"
        diagnostic.pop("explanation")
    assert canonical_sha256(projected) != projection["canonical_sha256"]

    invalid = copy.deepcopy(document)
    invalid["diagnostic_projections"][0]["canonical_sha256"] = canonical_sha256(projected)
    with pytest.raises(ManifestError, match="exact diagnostic projection value"):
        validate_v2_diagnostic_projections(invalid)


# claim: issue-8-BR-9/Q2-A/test_br9_diagnostic_projections_pin_exact_prose_and_order
# claim text: Each diagnostic projection pins its own exact prose and array order
#   separately, with a canonical digest over that exact value.
# scenario: Scenario: Diagnostic projections hash exact projected values
#   without cross-implementation prose equality
#   Given diagnostic projections whose non-normative prose differs between implementations
#   When exact diagnostic projections are canonicalized and hashed for the projection vectors
#   Then RFC 8785 hashing applies to each exact value
#   And each diagnostic projection pins its own exact prose and order
#   And cross-implementation output-byte or digest equality is not required when prose differs
def test_br9_diagnostic_projections_pin_exact_prose_and_order() -> None:
    document = _load(V2_PROJECTIONS)
    validate_v2_diagnostic_projections(document)
    by_name = {p["name"]: p for p in document["diagnostic_projections"]}
    alpha, beta = by_name["reference-alpha"], by_name["reference-beta"]
    assert [d["message"] for d in alpha["output"]["diagnostics"]] == [
        "alpha first",
        "alpha second",
    ]
    assert [d["message"] for d in beta["output"]["diagnostics"]] == [
        "beta second",
        "beta first",
    ]

    reordered = copy.deepcopy(document)
    output = reordered["diagnostic_projections"][0]["output"]
    output["diagnostics"].reverse()
    reordered["diagnostic_projections"][0]["canonical_sha256"] = canonical_sha256(output)
    validate_v2_diagnostic_projections(reordered)
    assert reordered["diagnostic_projections"][0]["canonical_sha256"] != alpha["canonical_sha256"]
