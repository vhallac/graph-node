"""Contract-only source-byte, identity, and decorator-rescan corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish source-byte, identity, and decorator-rescan vectors") and validate
against design/cli-json-contract.md §7.4–§9, §12, and §13. No runtime CLI or
resolver behavior is implemented; every expectation is contract-derived data
validated by tests/manifest_validation.py. Symbol IDs, body hashes, spans,
and framed-output bytes are independently re-derived from the pinned
Tree-sitter grammar (ADR 002) and RFC 8785 canonical serialization
(§7.5, §8.2–§8.4, §12, §13).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import tree_sitter_python
from manifest_validation import framed_bytes_sha256, validate_case
from tree_sitter import Language, Parser

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
MANIFESTS = FIXTURES / "manifests"
BYTES = FIXTURES / "sources" / "bytes"

GOLDENS = tuple(
    MANIFESTS / f"{name}.json"
    for name in (
        "bytes-decorated-deco-target",
        "bytes-decorated-fetch",
        "bytes-onesuite-inline",
        "bytes-commented-tail-comment",
        "bytes-reorder-before",
        "bytes-reorder-after",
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

DECO_TARGET_ID = "0246a0fdd44415b34a779225b8024c56d4cec005faf58388b47f951b2d541542"
INLINE_ID = "5460feb3fc0991c3ef1017486125d2da5c88ecc051cf5aa555f433d176adc9e1"
FETCH_ID = "bb9543de2ef7f54ab451b512afd66c9fe647053ee5431d3f57f47b2272b0a223"
ONE_INLINE_ID = "1464a33d586c7b96027a2450650718beb693d3aaf4eb3af85ceebae2d0403a53"
TAIL_ID = "95441ed732dd8866ac3e69da5c915e2b9497986a5ca4e9ab1671ebc83de35daf"
BEFORE_ID = "8ca57b886c10c1fd45fff6ac9f561d4ace5443c34ea8277e6317a52382d639f7"
AFTER_ID = "6d5131546db9adcd8bd5c2b83f1d9c2d65004bbf760cd46a37b45e1511bf77cb"

LANG = Language(tree_sitter_python.language())
PARSER = Parser(LANG)


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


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


def _loc(point: tuple[int, int], offset: int) -> dict:
    return {"row": point[0], "col": point[1], "offset": offset}


def _definitions(path: Path) -> dict[str, dict]:
    """Map each top-level defined name to its §8.2 location facts from the
    pinned Tree-sitter grammar — the independent derivation anchor."""
    text = path.read_bytes()
    tree = PARSER.parse(text)
    out: dict[str, dict] = {}

    def visit(node):
        if node.type == "function_definition":
            name_node = node.child_by_field_name("name")
            name = text[name_node.start_byte:name_node.end_byte].decode()
            block = node.child_by_field_name("body")
            colon = next(c for c in node.children if c.type == ":")
            kw = node.children[0]
            out[name] = {
                "text": text,
                "start": _loc(node.start_point, node.start_byte),
                "end": _loc(node.end_point, node.end_byte),
                "signature": text[kw.start_byte:colon.end_byte].decode(),
                "block_start": block.start_byte,
                "block_end": block.end_byte,
            }
        for child in node.children:
            visit(child)

    visit(tree.root_node)
    return out


def _expected_start(path: Path, name: str) -> dict:
    """The §8.2 definition start: first decorator when present, else the
    def/async def keyword. Decorated definitions are located from the
    decorated_definition node of the pinned grammar."""
    text = path.read_bytes()
    tree = PARSER.parse(text)
    result: list = []

    def visit(node):
        if node.type == "decorated_definition":
            fn = node.children_by_field_name("definition")[0]
            name_node = fn.child_by_field_name("name")
            if text[name_node.start_byte:name_node.end_byte].decode() == name:
                result.append(_loc(node.start_point, node.start_byte))
        for child in node.children:
            visit(child)

    visit(tree.root_node)
    if result:
        return result[0]
    return _definitions(path)[name]["start"]


# claim: issue-1-SC-3/source-byte-sources
# SC-3: minimal decorated, commented, blank-line, one-line-suite, and
# decorator-reordering-pair sources exist — no unrelated content (DATA-6).
def test_sc3_source_byte_sources_are_minimal() -> None:
    text = (BYTES / "decorated.py").read_text(encoding="utf-8")
    assert text.count("@") == 2  # exactly the two decorator lines
    assert "def deco_target(x):" in text and "def inline(v):" in text
    assert "async def fetch(url):" in text
    assert "# leading comment" in text and "# middle comment" in text
    # exactly the two call sites
    assert text.count("inline(x)") == 1 and text.count("inline(y)") == 1
    text = (BYTES / "onesuite.py").read_text(encoding="utf-8")
    assert text == "def inline():\n    return 7\n"
    text = (BYTES / "commented.py").read_text(encoding="utf-8")
    assert text.count("#") == 2  # leading and trailing comments only
    assert "def tail_comment(x):" in text
    text = (BYTES / "reorder_pair.py").read_text(encoding="utf-8")
    # The decorator-reordering pair: @d_a/@d_b then @d_b/@d_a, identical bodies.
    assert "@d_a\n@d_b\ndef before(x):" in text
    assert "@d_b\n@d_a\ndef after(x):" in text
    assert text.count("return x") == 2


# claim: issue-1-SC-4/source-byte-goldens
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never snapshots.
def test_sc4_source_byte_goldens_are_contract_shaped() -> None:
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
        assert manifest["arguments"]["root"] == "tests/fixtures/sources/bytes"


# claim: issue-1-BVR-10/identity-fields
# BVR-10: identity is snapshot-scoped over exactly the five approved fields;
# signature/body hash are attributes; no edit stability or order independence.
def test_bvr10_identity_is_five_fields_only() -> None:
    deco = _load(MANIFESTS / "bytes-decorated-deco-target.json")["expectation"]["result"]
    by_qname = {s["qualified_name"]: s for s in deco["symbols"]}
    assert by_qname["bytes.decorated.deco_target"]["id"] == DECO_TARGET_ID
    assert by_qname["bytes.decorated.inline"]["id"] == INLINE_ID
    for symbol in deco["symbols"]:
        # Identity input is exactly the five approved fields: re-deriving the
        # §7.5 array reproduces the ID; changing an attribute would not.
        assert _symbol_id(symbol) == symbol["id"]
        assert symbol["signature"] not in json.dumps(
            [symbol["language"], symbol["qualified_name"], symbol["kind"],
             symbol["path"], symbol["start"]]
        )
        assert symbol["body_hash"] not in json.dumps(
            [symbol["language"], symbol["qualified_name"], symbol["kind"],
             symbol["path"], symbol["start"]]
        )
    # Distinct definitions in distinct modules share a last segment but never
    # an ID (decorated.py's inline vs onesuite.py's inline).
    one = _load(MANIFESTS / "bytes-onesuite-inline.json")["expectation"]["result"]
    assert one["symbols"][0]["id"] == ONE_INLINE_ID
    assert one["symbols"][0]["id"] != INLINE_ID
    assert one["symbols"][0]["qualified_name"].endswith(".inline")
    # The decorator-reordering pair: equal body bytes and body hashes, but a
    # different identity start — and therefore a different symbol ID. No
    # order-independent identity or cache-reuse guarantee exists (§7.4).
    before = _load(MANIFESTS / "bytes-reorder-before.json")["expectation"]["result"]["symbols"][0]
    after = _load(MANIFESTS / "bytes-reorder-after.json")["expectation"]["result"]["symbols"][0]
    assert before["id"] == BEFORE_ID and after["id"] == AFTER_ID
    assert before["body_hash"] == after["body_hash"]
    assert before["signature"].replace("before", "after") == after["signature"]
    assert (before["start"], before["end"]) != (after["start"], after["end"])
    assert _symbol_id(before) == before["id"] and _symbol_id(after) == after["id"]
    before_neg = _load(MANIFESTS / "bytes-reorder-before.json")["expectation"][
        "negative_assertions"
    ]
    after_neg = _load(MANIFESTS / "bytes-reorder-after.json")["expectation"]["negative_assertions"]
    assert any("no edit-stable identity" in n for n in before_neg)
    assert any("rescan" in n and "no order-independent identity" in n for n in after_neg)


# claim: issue-1-BVR-13/locations
# BVR-13: locations use zero-based rows, UTF-8 byte positions, end-exclusive
# spans, decorator-aware starts, and block-node ends.
def test_bvr13_locations_rederive_from_pinned_grammar() -> None:
    checks = {
        "bytes-decorated-deco-target": ("decorated.py", ["deco_target", "inline"]),
        "bytes-decorated-fetch": ("decorated.py", ["fetch"]),
        "bytes-onesuite-inline": ("onesuite.py", ["inline"]),
        "bytes-commented-tail-comment": ("commented.py", ["tail_comment"]),
        "bytes-reorder-before": ("reorder_pair.py", ["before"]),
        "bytes-reorder-after": ("reorder_pair.py", ["after"]),
    }
    for manifest_name, (_source, names) in checks.items():
        result = _load(MANIFESTS / f"{manifest_name}.json")["expectation"]["result"]
        assert [s["qualified_name"].rsplit(".", 1)[1] for s in result["symbols"]] == names
        for symbol in result["symbols"]:
            path = BYTES / symbol["path"]
            facts = _definitions(path)[symbol["qualified_name"].rsplit(".", 1)[1]]
            # Definition span: end at the pinned block node's parent end,
            # start at the first decorator or the def/async def keyword.
            assert symbol["end"] == facts["end"]
            assert symbol["start"] == _expected_start(
                path, symbol["qualified_name"].rsplit(".", 1)[1]
            )
            # Zero-based rows, UTF-8 byte positions, end-exclusive spans.
            text = path.read_bytes()
            assert text[symbol["start"]["offset"]:symbol["end"]["offset"]].decode("utf-8")
            assert symbol["start"]["row"] >= 0 and symbol["end"]["row"] >= 0
    # Decorator-aware starts: the decorated definitions start at their first
    # decorator line, not the def keyword.
    deco = _load(MANIFESTS / "bytes-decorated-deco-target.json")["expectation"]["result"]
    target = next(s for s in deco["symbols"] if s["qualified_name"].endswith(".deco_target"))
    text = (BYTES / "decorated.py").read_bytes()
    assert text[target["start"]["offset"]:target["start"]["offset"] + 4] == b"@d_a"
    assert target["start"]["row"] == 8
    before = _load(MANIFESTS / "bytes-reorder-before.json")["expectation"]["result"]["symbols"][0]
    after = _load(MANIFESTS / "bytes-reorder-after.json")["expectation"]["result"]["symbols"][0]
    text = (BYTES / "reorder_pair.py").read_bytes()
    assert text[before["start"]["offset"]:before["start"]["offset"] + 4] == b"@d_a"
    assert text[after["start"]["offset"]:after["start"]["offset"] + 4] == b"@d_b"
    assert after["start"]["row"] == 14


# claim: issue-1-BVR-14/slices-and-rescan
# BVR-14: signatures and body hashes use exactly the specified source slices;
# decorators, headers, and out-of-block bytes are excluded; decorator
# reordering requires a rescan.
def test_bvr14_signature_and_body_slices_are_exact() -> None:
    checks = {
        "bytes-decorated-deco-target": ("decorated.py", ["deco_target", "inline"]),
        "bytes-decorated-fetch": ("decorated.py", ["fetch"]),
        "bytes-onesuite-inline": ("onesuite.py", ["inline"]),
        "bytes-commented-tail-comment": ("commented.py", ["tail_comment"]),
        "bytes-reorder-before": ("reorder_pair.py", ["before"]),
        "bytes-reorder-after": ("reorder_pair.py", ["after"]),
    }
    for manifest_name, (_source, _names) in checks.items():
        result = _load(MANIFESTS / f"{manifest_name}.json")["expectation"]["result"]
        for symbol in result["symbols"]:
            path = BYTES / symbol["path"]
            short = symbol["qualified_name"].rsplit(".", 1)[1]
            facts = _definitions(path)[short]
            text = path.read_bytes()
            # Signature: exactly the def/async def header through its colon,
            # no normalization.
            assert symbol["signature"] == facts["signature"]
            assert symbol["signature"] == text[
                text.index(symbol["signature"].encode(), symbol["start"]["offset"]):
                text.index(symbol["signature"].encode(), symbol["start"]["offset"])
                + len(symbol["signature"].encode())
            ].decode("utf-8")
            # Body hash: exactly the block node slice, no normalization.
            body = text[facts["block_start"]:facts["block_end"]]
            assert hashlib.sha256(body).hexdigest() == symbol["body_hash"]
    # Exclusions, byte-anchored: decorators and the header are outside the
    # block slice; the leading in-suite comment sits inside the definition
    # span but outside the block slice; the trailing module comment is
    # outside the definition span entirely.
    deco = _load(MANIFESTS / "bytes-decorated-deco-target.json")["expectation"]["result"]
    target = next(s for s in deco["symbols"] if s["qualified_name"].endswith(".deco_target"))
    text = (BYTES / "decorated.py").read_bytes()
    block = text[110:181]
    assert b"@d_a" not in block and b"@d_b" not in block
    assert b"def deco_target" not in block
    leading = text.index(b"# leading comment")
    assert target["start"]["offset"] <= leading < target["end"]["offset"]
    assert leading not in range(110, 181)
    tail = _load(MANIFESTS / "bytes-commented-tail-comment.json")["expectation"]["result"]
    tail_symbol = tail["symbols"][0]
    ctext = (BYTES / "commented.py").read_bytes()
    trailing = ctext.index(b"# trailing comment")
    assert trailing >= tail_symbol["end"]["offset"]
    one = _load(MANIFESTS / "bytes-onesuite-inline.json")["expectation"]["result"]
    otext = (BYTES / "onesuite.py").read_bytes()
    assert one["symbols"][0]["body_hash"] == hashlib.sha256(otext[18:26]).hexdigest()
    assert otext[18:22] == b"retu" and otext[25:26] == b"7"  # the one-line suite bytes
    # Decorator reordering requires a rescan: the pair's spans and IDs differ
    # purely through the reordered decorator lines (see BVR-10 assertions).
    negatives = _load(MANIFESTS / "bytes-reorder-after.json")["expectation"]["negative_assertions"]
    assert any("reordering decorators requires a rescan" in n for n in negatives)


# claim: issue-1-BVR-15/ids-and-ordering
# BVR-15: symbol IDs are lowercase SHA-256 over the specified canonical
# array; symbol and call-site ordering follow the contract tuples.
def test_bvr15_ids_lowercase_and_ordering_follows_tuples() -> None:
    deco = _load(MANIFESTS / "bytes-decorated-deco-target.json")["expectation"]["result"]
    for symbol in deco["symbols"]:
        assert re.fullmatch(r"[0-9a-f]{64}", symbol["id"])  # lowercase hex
        assert _symbol_id(symbol) == symbol["id"]
    # Symbol order: sorted by (path, start, qualified_name, kind, id).
    symbols = deco["symbols"]
    tuples = [
        (s["path"], s["start"]["offset"], s["qualified_name"], s["kind"], s["id"])
        for s in symbols
    ]
    assert tuples == sorted(tuples)
    assert [s["qualified_name"] for s in symbols] == [
        "bytes.decorated.deco_target", "bytes.decorated.inline",
    ]
    # Call sites within a record are sorted by (path, start, end).
    inline = next(s for s in symbols if s["qualified_name"].endswith(".inline"))
    sites = inline["call_sites"]
    site_tuples = [(c["path"], c["start"]["offset"], c["end"]["offset"]) for c in sites]
    assert site_tuples == sorted(site_tuples)
    assert [(c["start"]["row"], c["start"]["offset"]) for c in sites] == [(12, 114), (15, 154)]
    # Edges are sorted by (source_id, target_id, call_site path/start/end, state).
    edges = deco["edges"]
    edge_tuples = [
        (e["source_id"], e["target_id"], e["call_site"]["path"],
         e["call_site"]["start"]["offset"], e["call_site"]["end"]["offset"], e["state"])
        for e in edges
    ]
    assert edge_tuples == sorted(edge_tuples)
    # The tie-break rule: canonical-record bytes, never execution order —
    # asserted in the goldens' ordering facts (§9, §10, §11.2).
    for path in GOLDENS:
        manifest = _load(path)
        assert manifest["expectation"]["deterministic_bytes"]["covers"] == "framed-output"


# claim: issue-1-DATA-2/record-fields
# DATA-2: records carry qualified identity, kind, language, definition
# location, signature, full body hash, call sites; edges carry targets,
# states, and ranges.
def test_data2_record_and_edge_fields_are_complete() -> None:
    deco = _load(MANIFESTS / "bytes-decorated-deco-target.json")["expectation"]["result"]
    for symbol in deco["symbols"]:
        assert set(symbol) == SYMBOL_FIELDS
        assert symbol["language"] == "python" and symbol["kind"] == "function"
        assert set(symbol["start"]) == {"row", "col", "offset"}
        assert set(symbol["end"]) == {"row", "col", "offset"}
        assert re.fullmatch(r"[0-9a-f]{64}", symbol["body_hash"])
    inline = next(s for s in deco["symbols"] if s["qualified_name"].endswith(".inline"))
    assert len(inline["call_sites"]) == 2
    for site in inline["call_sites"]:
        assert set(site) == {"path", "start", "end"}
    assert len(deco["edges"]) == 2
    for edge in deco["edges"]:
        assert set(edge) == EDGE_FIELDS
        assert edge["state"] == "resolved"
        assert isinstance(edge["target_id"], str) and edge["source_id"] and edge["target_id"]
        assert edge["target_id"] == INLINE_ID and edge["source_id"] == DECO_TARGET_ID
        assert set(edge["call_site"]) == {"path", "start", "end"}


# claim: issue-1-DATA-3/source-byte-deterministic-bytes
# DATA-3: deterministic-byte expectations cover the framed-output payload
# exactly; the digest is verified against the framed bytes (§12, §13).
def test_data3_source_byte_deterministic_bytes_match_framed_payload() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["result"])


# claim: issue-1-DATA-6/source-byte-ordering-minimality
# DATA-6: every source case is minimal and carries independent positive and
# negative expectations with contract-tuple ordering facts.
def test_data6_source_byte_cases_are_minimal_with_negatives() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        expectation = manifest["expectation"]
        assert expectation["negative_assertions"], manifest["case_id"]
        # Minimal: one queried definition per case, depth 1, no diagnostics.
        assert expectation["result"]["status"] == "ok"
        assert expectation["result"]["diagnostics"] == []
        assert expectation["result"]["query"]["depth"] == 1
        assert len(manifest["arguments"]["symbol"].split(".")) >= 3
        # Independent negative expectations reference contract sections.
        for negative in expectation["negative_assertions"]:
            assert "§" in negative
