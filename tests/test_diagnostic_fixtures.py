"""Contract-only diagnostic/usage/operational corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish unsupported, syntax, usage, operational, and mixed-uncertainty
cases") and .todo/specs/issue-8.feature, and validate against
design/cli-json-contract.md §§1, 4–6, 8, 11–12, 14, and 17. No runtime CLI
or resolver behavior is implemented; every expectation is contract-derived
data validated by tests/manifest_validation.py. Symbol IDs, body hashes,
error-document framing bytes, and the syntax-error span are independently
re-derived from the pinned Tree-sitter grammar (ADR 002) and RFC 8785
canonical serialization (§7.5, §8.4, §12, §13).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path

import pytest
import tree_sitter_python
from manifest_validation import (
    ManifestError,
    framed_bytes_sha256,
    validate_case,
    validate_v2_diagnostic_vectors,
)
from tree_sitter import Language, Parser

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
MANIFESTS = FIXTURES / "manifests"
SOURCES = FIXTURES / "sources"

UNSUPPORTED = MANIFESTS / "unsupported-file-incomplete.json"
SYNTAX = MANIFESTS / "syntax-error-incomplete.json"
MIXED = MANIFESTS / "mixed-incomplete-no-match.json"
ALIAS_ROOT = MANIFESTS / "alias-root-flag-exit0.json"
USAGE_SWITCH = MANIFESTS / "usage-unknown-switch-exit2.json"
USAGE_DUAL = MANIFESTS / "usage-dual-root-exit2.json"
OPERATIONAL = MANIFESTS / "operational-root-unreadable-exit1.json"
V2_VECTORS = TESTS / "synthetic" / "v2" / "diagnostic-conformance-vectors.json"

GOLDENS = (UNSUPPORTED, SYNTAX, MIXED, ALIAS_ROOT)
NEGATIVES = (USAGE_SWITCH, USAGE_DUAL, OPERATIONAL)
USAGE_CASES = (USAGE_SWITCH, USAGE_DUAL)
ALL = GOLDENS + NEGATIVES

TARGET_ID = "df38e7d8c3d57d6649e00446c61451a635069ac0341f2417f58c04c238f0ea0b"
USABLE_ID = "d5ec7cd95081fadd746e480fba534f834c9728bb177c9d8218b43ee25bb9a154"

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


def _grammar_error_span() -> tuple[dict, dict]:
    """Independently re-derive the syntax-error span with the pinned grammar.

    §11.1: a syntax diagnostic uses the path and source span of the affected
    construct (BVR-13). The affected construct is the pinned parser's ERROR
    node; locations are zero-based rows and UTF-8 byte offsets (§8.2).
    """
    lang = Language(tree_sitter_python.language())
    parser = Parser(lang)
    tree = parser.parse((SOURCES / "syntax_broken.py").read_bytes())

    def find_error(node):
        if node.type == "ERROR":
            return node
        for child in node.children:
            found = find_error(child)
            if found is not None:
                return found
        return None

    error = find_error(tree.root_node)
    assert error is not None, "fixture must keep its grammar ERROR node"
    start = {"row": error.start_point[0], "col": error.start_point[1], "offset": error.start_byte}
    end = {"row": error.end_point[0], "col": error.end_point[1], "offset": error.end_byte}
    return start, end


# claim: issue-1-SC-3/diagnostic-sources
# SC-3: minimal sources exist for an unsupported file, a syntax error, and
# the mixed incomplete/no-match case — no unrelated content (DATA-6).
def test_sc3_diagnostic_sources_are_minimal() -> None:
    text = (SOURCES / "diag_plain.py").read_text(encoding="utf-8")
    # The reliable part of every incomplete corpus query: one plain def.
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["target"]
    assert "return 1" in text
    text = (SOURCES / "syntax_broken.py").read_text(encoding="utf-8")
    # One malformed statement plus one intact def queried by the goldens.
    assert "x = = 1" in text
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["usable"]
    text = (SOURCES / "notes.txt").read_text(encoding="utf-8")
    # A non-.py sibling file: the unsupported-file gap source.
    assert text.strip() == "not a python source file"


# claim: issue-1-SC-4/diagnostic-goldens
# SC-4: golden/negative expectations carry contract-derived result/error
# bytes, exit, diagnostics, and negative assertions — never snapshots.
def test_sc4_goldens_are_contract_shaped_with_negatives() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "golden"
        assert expectation["exit"] == 0
        assert expectation["error"] is None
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
        assert expectation["negative_assertions"]


def test_sc4_negatives_are_contract_shaped_with_negatives() -> None:
    for path in NEGATIVES:
        manifest = _load(path)
        validate_case(manifest)  # must not raise
        expectation = manifest["expectation"]
        assert expectation["kind"] == "negative"
        assert expectation["result"] is None
        error = expectation["error"]
        assert set(error) == {"error"}
        assert set(error["error"]) == {"kind", "code", "message"}
        assert expectation["diagnostics"] == []
        assert expectation["negative_assertions"]


def test_sc4_deterministic_bytes_match_framed_payload() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["result"])
    for path in NEGATIVES:
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["error"])


def test_sc4_symbol_ids_and_body_hashes_rederive_independently() -> None:
    checks = {
        UNSUPPORTED: [TARGET_ID],
        SYNTAX: [USABLE_ID],
        ALIAS_ROOT: [TARGET_ID],
    }
    for path, expected_ids in checks.items():
        result = _load(path)["expectation"]["result"]
        assert [s["id"] for s in result["symbols"]] == expected_ids
        for symbol in result["symbols"]:
            assert _symbol_id(symbol) == symbol["id"]
            assert set(symbol) == SYMBOL_FIELDS
            text = (SOURCES / symbol["path"]).read_bytes()
            body = _body_slice(text, symbol)
            assert hashlib.sha256(body).hexdigest() == symbol["body_hash"]
            # The body slice is the real source bytes (§8.4).
            assert symbol["body_hash"] != hashlib.sha256(symbol["signature"].encode()).hexdigest()


# claim: issue-1-BVR-1/diagnostic-root-alias
# BVR-1: `-C` exactly aliases `--root`; supplying both is a usage error.
def test_bvr1_alias_root_flag_is_byte_identical() -> None:
    base = _load(UNSUPPORTED)["expectation"]
    alias = _load(ALIAS_ROOT)["expectation"]
    # Identical arguments resolve to the identical result document.
    assert alias["result"]["query"] == base["result"]["query"]
    assert alias["deterministic_bytes"]["sha256"] == base["deterministic_bytes"]["sha256"]
    # The flag is an invocation detail, never a result field.
    assert "root_flag" not in alias["result"]["query"]
    assert _load(ALIAS_ROOT)["arguments"]["root_flag"] == "-C"


def test_bvr1_dual_root_is_usage_error_exit2() -> None:
    manifest = _load(USAGE_DUAL)
    expectation = manifest["expectation"]
    assert expectation["exit"] == 2
    assert expectation["error"]["error"]["kind"] == "usage"
    # The conflict message names both flags: the contract's exact dual case (§1).
    assert "--root" in expectation["error"]["error"]["message"]
    assert "-C" in expectation["error"]["error"]["message"]


# claim: issue-1-BVR-8/diagnostic-diagnostics-are-problems
# BVR-8: all result diagnostics are problems; `ok` exactly means no
# diagnostics; no parallel `problems[]` channel appears.
def test_bvr8_incomplete_never_coexists_with_ok_channel() -> None:
    for path in (UNSUPPORTED, SYNTAX, MIXED):
        result = _load(path)["expectation"]["result"]
        # A problem diagnostic is present, so the status is not `ok` (§5).
        assert result["status"] != "ok"
        assert result["diagnostics"]
        assert "problems" not in result
        for diag in result["diagnostics"]:
            assert set(diag) == DIAG_FIELDS


def test_bvr8_error_documents_are_not_result_diagnostics() -> None:
    for path in NEGATIVES:
        expectation = _load(path)["expectation"]
        # The structured error lives on stderr only: no result document, no
        # result diagnostics channel (§6, §11.1).
        assert expectation["result"] is None
        assert expectation["diagnostics"] == []


# claim: issue-1-BVR-9/diagnostic-status-precedence
# BVR-9: precedence is `incomplete` > `ambiguous` > `dynamic` >
# `unresolved` > `ok`; causes remain in diagnostics/edge states only.
def test_bvr9_incomplete_outranks_unresolved_in_mixed_case() -> None:
    result = _load(MIXED)["expectation"]["result"]
    codes = [d["code"] for d in result["diagnostics"]]
    # The no-match condition is present…
    assert "no_matching_definition" in codes
    assert result["symbols"] == [] and result["edges"] == []
    # …but the syntax-affected file selects the higher-precedence status.
    assert result["status"] == "incomplete"
    assert "problems" not in result


def test_bvr9_single_uncertainty_selects_its_own_status() -> None:
    # Unsupported file and syntax file alone: incomplete (§5).
    assert _load(UNSUPPORTED)["expectation"]["result"]["status"] == "incomplete"
    assert _load(SYNTAX)["expectation"]["result"]["status"] == "incomplete"


# claim: issue-1-BVR-13/diagnostic-locations
# BVR-13: locations use zero-based rows, UTF-8 byte positions, and
# end-exclusive spans; the syntax span re-derives independently.
def test_bvr13_syntax_span_rederives_from_pinned_grammar() -> None:
    result = _load(SYNTAX)["expectation"]["result"]
    diag = next(d for d in result["diagnostics"] if d["code"] == "syntax_error")
    start, end = _grammar_error_span()
    assert diag["path"] == "syntax_broken.py"
    assert diag["start"] == start
    assert diag["end"] == end
    # End-exclusive, zero-width byte difference: the affected `=` token.
    assert end["offset"] - start["offset"] == 1
    assert start["row"] == 0 and start["col"] == 4


def test_bvr13_unsupported_diagnostic_has_null_span() -> None:
    result = _load(UNSUPPORTED)["expectation"]["result"]
    diag = next(d for d in result["diagnostics"] if d["code"] == "unsupported_file")
    # §11.1 unsupported-file form: repository-relative path, null span.
    assert diag["path"] == "notes.txt"
    assert diag["start"] is None and diag["end"] is None


# claim: issue-1-BVR-18/diagnostic-location-semantics
# BVR-18: diagnostics keep approved query/file/source-span location
# semantics; usage/operational errors stay out of result diagnostics.
def test_bvr18_location_forms_are_exactly_approved() -> None:
    # Query-level form: all-null location (§11.1).
    mixed = _load(MIXED)["expectation"]["result"]
    nomatch = next(d for d in mixed["diagnostics"] if d["code"] == "no_matching_definition")
    assert nomatch["path"] is None and nomatch["start"] is None and nomatch["end"] is None
    # File form: path with null span; source-span form: path plus span.
    unsupported = _load(UNSUPPORTED)["expectation"]["result"]["diagnostics"][0]
    assert unsupported["start"] is None and unsupported["end"] is None
    syntax = _load(SYNTAX)["expectation"]["result"]["diagnostics"][0]
    assert syntax["start"] is not None and syntax["end"] is not None


def test_bvr18_exit_document_channel_separation() -> None:
    for path in GOLDENS:
        expectation = _load(path)["expectation"]
        for diag in expectation["diagnostics"]:
            assert diag["code"] not in {"usage_error", "operational_error"}
    for path in NEGATIVES:
        expectation = _load(path)["expectation"]
        assert expectation["error"] is not None and expectation["result"] is None


# claim: issue-1-BVR-20/diagnostic-decision-table
# BVR-20: the decision table rows produce the right channel and exit:
# result JSON exit 0; usage errors exit 2; operational errors exit 1.
def test_bvr20_result_rows_exit_zero_with_no_error() -> None:
    for path in GOLDENS:
        expectation = _load(path)["expectation"]
        assert expectation["result"] is not None
        assert expectation["error"] is None
        assert expectation["exit"] == 0


def test_bvr20_usage_rows_exit_two_without_stdout() -> None:
    for path in USAGE_CASES:
        expectation = _load(path)["expectation"]
        # No stdout: no result document exists for a bad invocation (§6).
        assert expectation["result"] is None
        assert expectation["error"]["error"]["kind"] == "usage"
        assert expectation["exit"] == 2


def test_bvr20_operational_row_exits_one_without_stdout() -> None:
    expectation = _load(OPERATIONAL)["expectation"]
    assert expectation["result"] is None
    assert expectation["error"]["error"]["kind"] == "operational"
    # Existing-but-unreadable root: operational, not usage (§6).
    assert expectation["exit"] == 1


# claim: issue-1-DATA-3/diagnostic-case-components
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
        assert isinstance(expectation["diagnostics"], list)
        assert isinstance(expectation["negative_assertions"], list)


# claim: issue-1-DATA-4/diagnostic-diagnostic-fields
# DATA-4: diagnostics carry code, message, path, start, end — including the
# approved null forms; error documents carry their structured fields.
def test_data4_diagnostic_fields_and_null_forms() -> None:
    for path in GOLDENS:
        for diag in _load(path)["expectation"]["diagnostics"]:
            assert set(diag) == DIAG_FIELDS
            assert isinstance(diag["code"], str) and diag["code"]
            assert isinstance(diag["message"], str) and diag["message"]
    # Error documents keep kind/code/message and no location fields (§11.1).
    for path in NEGATIVES:
        error = _load(path)["expectation"]["error"]["error"]
        assert set(error) == {"kind", "code", "message"}
        assert error["kind"] in {"usage", "operational"}
        assert "path" not in error and "start" not in error


# claim: issue-1-DATA-6/diagnostic-negatives-and-minimality
# DATA-6: every golden/negative carries independent negative assertions and
# the sources stay minimal with no unrelated definitions/references.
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
        "diag_plain.py": 2,
        "syntax_broken.py": 4,
        "notes.txt": 1,
    }
    for name, max_lines in limits.items():
        text = (SOURCES / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) <= max_lines, name


def test_all_manifests_reject_structural_corruption() -> None:
    with pytest.raises(ManifestError):
        broken = _load(SYNTAX)
        del broken["expectation"]
        validate_case(broken)


# claim: issue-8-SC-3/3/test_sc3_v2_prose_and_explanation_are_non_normative
# claim text: V2 message prose and explanatory material may differ while
#   structured diagnostic fields and exit remain normative.
# scenario: Scenario: Message prose is non-normative but structured outcomes remain normative
#   Given result and stderr documents containing message prose, explanatory
#   material, structured schemas, codes, locations, and exits
#   When the maintainer publishes the target contract
#   Then message prose and explanatory material are non-normative
#   And structured schemas, codes, locations, and exits remain normative
def test_sc3_v2_prose_and_explanation_are_non_normative() -> None:
    document = _load(V2_VECTORS)
    validate_v2_diagnostic_vectors(document)
    case = document["equivalence_cases"][0]
    left = case["left"]["diagnostics"][0]
    right = case["right"]["diagnostics"][0]
    assert left["message"] != right["message"]
    assert left["explanation"] != right["explanation"]
    for field in ("code", "path", "start", "end"):
        assert left[field] == right[field]
    assert case["left"]["exit"] == case["right"]["exit"]
    stderr = document["equivalence_cases"][1]
    assert stderr["left"]["error"]["message"] != stderr["right"]["error"]["message"]
    assert stderr["left"]["error"]["explanation"] != stderr["right"]["error"]["explanation"]
    for field in ("kind", "code"):
        assert stderr["left"]["error"][field] == stderr["right"]["error"][field]
    assert stderr["left"]["exit"] == stderr["right"]["exit"]

    for field, value in (
        ("code", "different_code"),
        ("path", "other.py"),
        ("start", {"row": 9, "col": 9, "offset": 90}),
        ("end", {"row": 9, "col": 10, "offset": 91}),
    ):
        invalid = copy.deepcopy(document)
        invalid["equivalence_cases"][0]["right"]["diagnostics"][0][field] = value
        with pytest.raises(ManifestError, match="normative diagnostic fields"):
            validate_v2_diagnostic_vectors(invalid)
    invalid = copy.deepcopy(document)
    invalid["equivalence_cases"][0]["right"]["exit"] = 1
    with pytest.raises(ManifestError, match="preserve exit"):
        validate_v2_diagnostic_vectors(invalid)
    invalid = copy.deepcopy(document)
    invalid["equivalence_cases"][1]["right"]["error"]["code"] = "different_code"
    with pytest.raises(ManifestError, match="normative error fields"):
        validate_v2_diagnostic_vectors(invalid)


# claim: issue-8-EXT-2/3.a/test_ext2_prose_only_variation_preserves_conformance
# claim text: If only message prose or explanatory material differs, V2
#   conformance remains valid when normative fields and ordering hold.
# scenario: Scenario: Prose-only variation preserves conformance
#   Given two diagnostic outputs differ only in non-normative message prose
#   And normative schema, code, location, and ordering semantics hold
#   When a downstream implementer decides contract conformance
#   Then conformance remains valid
#   And an exact diagnostic projection may differ
# claim: issue-8-BR-3/Acceptance-3/test_ext2_prose_only_variation_preserves_conformance
# claim text: The suite includes discriminating negative checks for prose
#   variation, call-site ownership, unpinned kind mappings, and unlisted deltas.
# scenario: Scenario: Prose-only variation preserves conformance
#   Given two diagnostic outputs differ only in non-normative message prose
#   And normative schema, code, location, and ordering semantics hold
#   When a downstream implementer decides contract conformance
#   Then conformance remains valid
#   And an exact diagnostic projection may differ
def test_ext2_prose_only_variation_preserves_conformance() -> None:
    document = _load(V2_VECTORS)
    right = document["equivalence_cases"][0]["right"]["diagnostics"][0]
    right["message"] = "Another prose variant."
    del right["explanation"]
    stderr_right = document["equivalence_cases"][1]["right"]["error"]
    stderr_right["message"] = "Another stderr prose variant."
    del stderr_right["explanation"]
    validate_v2_diagnostic_vectors(document)
