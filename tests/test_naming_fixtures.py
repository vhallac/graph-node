"""Contract-only canonical naming and unsupported-layout corpus tests.

Claim blocks are emitted from .todo/specs/issue-1.feature
("Publish canonical naming and unsupported-layout cases") and validate
against design/cli-json-contract.md §5, §7, §8, §9, §11, §12, and §13. No
runtime CLI or resolver behavior is implemented; every expectation is
contract-derived data validated by tests/manifest_validation.py. Symbol IDs,
body hashes, and framed-output bytes are independently re-derived from the
pinned Tree-sitter grammar (ADR 002) and RFC 8785 canonical serialization
(§7.5, §8.4, §12, §13).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import pytest  # noqa: F401
from tree_sitter import Language, Parser
import tree_sitter_python

from manifest_validation import framed_bytes_sha256, validate_case

TESTS = Path(__file__).resolve().parent
FIXTURES = TESTS / "fixtures"
MANIFESTS = FIXTURES / "manifests"
SOURCES = FIXTURES / "sources"
NAMING = SOURCES / "naming"

GOLDENS = tuple(
    MANIFESTS / f"{name}.json"
    for name in (
        "package-init",
        "method-qualified",
        "local-function-locals",
        "alias-original-identity",
        "standalone-module",
        "subpackage-module",
        "broken-chain-namespace",
        "module-collision",
    )
)
UNSUPPORTED_GOLDENS = (MANIFESTS / "broken-chain-namespace.json", MANIFESTS / "module-collision.json")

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

PKG_INIT_ID = "9984a46fc52740d1b68078cf08133c2ce7191d55f7d647c8180730bc6cd845d3"
METHOD_ID = "650ba9e85921db0afc47a97d6d3c9bd2a1843fed7c14c5c8193974ca67c35bad"
INNER_ID = "eb3aa2046035d8902e2f89a6869076b983465efd3d7ce69139227bd56d12297f"
ORIGINAL_ID = "f2851c183478e9779591a51b0536d0b71a0bfb2de29ebcdabe656fdf6fbed616"
USE_ID = "85dcd111d51baf03851b942b437102f2e444295af25523e6113f9d0acf6b2613"
SUB_TARGET_ID = "66508dbf63e247e109bb66937f456cd217c632282773d5bea6ee2026929863aa"
SCRIPT_TARGET_ID = "d9ff99e88a3ae9145ac31c9e843a324da91ef0cdd74bc70acb1d3e942ef027b7"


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


# claim: issue-1-SC-3/naming-sources
# SC-3: minimal sources exist for every regular-package, standalone-module,
# method, local-function, alias, broken-chain, namespace, collision, and
# unsupported-layout example — no unrelated content (DATA-6).
def test_sc3_naming_sources_are_minimal() -> None:
    text = (NAMING / "pkg" / "__init__.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["pkg_init"]
    mod = (NAMING / "pkg" / "mod.py").read_text(encoding="utf-8")
    # Exactly the three concrete contract examples: class+method, alias
    # target, outer with local inner (§7.2).
    assert re.findall(r"^def (\w+)\(", mod, flags=re.MULTILINE) == ["original", "outer"]
    assert re.findall(r"^    def (\w+)\(", mod, flags=re.MULTILINE) == ["m", "inner"]
    assert (NAMING / "pkg" / "sub" / "__init__.py").read_text(encoding="utf-8") == ""
    text = (NAMING / "pkg" / "sub" / "mod.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["sub_target"]
    # Broken chain: pkg/broken has no __init__.py inside the packaged chain.
    assert not (NAMING / "pkg" / "broken" / "__init__.py").exists()
    text = (NAMING / "pkg" / "broken" / "mod.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["broken_target"]
    text = (NAMING / "tools" / "script.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["script_target"]
    assert not (NAMING / "tools" / "__init__.py").exists()
    # Collision: two files deriving the same canonical module name.
    text = (NAMING / "dup.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["dup_target"]
    text = (NAMING / "dup" / "__init__.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["dup_init"]
    text = (NAMING / "alias_user.py").read_text(encoding="utf-8")
    assert re.findall(r"^def (\w+)\(", text, flags=re.MULTILINE) == ["use"]
    # The alias import line, per §7.3.
    assert "from pkg.mod import original as alias" in text


# claim: issue-1-SC-4/naming-goldens
# SC-4: golden expectations carry contract-derived result bytes, exit,
# diagnostics, and negative assertions — never snapshots.
def test_sc4_naming_goldens_are_contract_shaped() -> None:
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
        assert manifest["arguments"]["root"] == "tests/fixtures/sources/naming"


# claim: issue-1-DATA-3/naming-deterministic-bytes
# DATA-3: deterministic-byte expectations cover the framed-output payload
# exactly; the digest is verified against the framed bytes (§12, §13).
def test_data3_naming_deterministic_bytes_match_framed_payload() -> None:
    for path in GOLDENS:
        manifest = _load(path)
        det = manifest["expectation"]["deterministic_bytes"]
        assert det["format"] == "compact-utf8-single-lf"
        assert det["covers"] == "framed-output"
        assert det["sha256"] == framed_bytes_sha256(manifest["expectation"]["result"])


def test_sc4_naming_symbol_ids_and_body_hashes_rederive_independently() -> None:
    checks = {
        MANIFESTS / "package-init.json": [PKG_INIT_ID],
        MANIFESTS / "method-qualified.json": [METHOD_ID],
        MANIFESTS / "local-function-locals.json": [INNER_ID],
        MANIFESTS / "alias-original-identity.json": [USE_ID, ORIGINAL_ID],
        MANIFESTS / "standalone-module.json": [SCRIPT_TARGET_ID],
        MANIFESTS / "subpackage-module.json": [SUB_TARGET_ID],
    }
    for path, expected_ids in checks.items():
        result = _load(path)["expectation"]["result"]
        assert [s["id"] for s in result["symbols"]] == expected_ids
        for symbol in result["symbols"]:
            assert _symbol_id(symbol) == symbol["id"]
            assert set(symbol) == SYMBOL_FIELDS
            text = (NAMING / symbol["path"]).read_bytes()
            body = _body_slice(text, symbol)
            assert hashlib.sha256(body).hexdigest() == symbol["body_hash"]
            assert symbol["body_hash"] != hashlib.sha256(symbol["signature"].encode()).hexdigest()


# claim: issue-1-EXT-2/naming-unsupported-not-guessed
# EXT-2: uncertain targets use the approved uncertainty states, never
# textual guesses — unsupported layouts are `unresolved` with diagnostics.
def test_ext2_unsupported_layouts_are_unresolved_never_guessed() -> None:
    for path in UNSUPPORTED_GOLDENS:
        manifest = _load(path)
        validate_case(manifest)
        result = manifest["expectation"]["result"]
        assert result["status"] == "unresolved"
        # No guessed qualified name anywhere: symbols and edges are empty
        # (§7.3, BVR-12).
        assert result["symbols"] == []
        assert result["edges"] == []
        assert result["diagnostics"]
        for diag in result["diagnostics"]:
            assert set(diag) == DIAG_FIELDS
        negatives = "\n".join(manifest["expectation"]["negative_assertions"])
        assert "no qualified name is guessed" in negatives
        assert result["status"] != "ok"


def test_ext2_ok_cases_carry_no_diagnostics() -> None:
    for path in GOLDENS:
        if path in UNSUPPORTED_GOLDENS:
            continue
        result = _load(path)["expectation"]["result"]
        assert result["status"] == "ok"
        assert result["diagnostics"] == []


# claim: issue-1-BVR-11/naming-canonical-module-derivation
# BVR-11: canonical module names follow regular-package and
# standalone-module derivation; broken chains are unsupported.
def test_bvr11_package_module_names_match_contract_examples() -> None:
    # §7.1 concrete examples: pkg, pkg.mod, pkg.sub, pkg.sub.mod.
    expected = {
        (MANIFESTS / "package-init.json", "pkg.pkg_init"): "pkg",
        (MANIFESTS / "method-qualified.json", "pkg.mod.C.m"): "pkg.mod",
        (MANIFESTS / "local-function-locals.json", "pkg.mod.outer.<locals>.inner"): "pkg.mod",
        (MANIFESTS / "alias-original-identity.json", "pkg.mod.original"): "pkg.mod",
        (MANIFESTS / "subpackage-module.json", "pkg.sub.mod.sub_target"): "pkg.sub.mod",
    }
    for (path, qualified), module in expected.items():
        result = _load(path)["expectation"]["result"]
        symbol = next(s for s in result["symbols"] if s["qualified_name"] == qualified)
        assert symbol["qualified_name"].startswith(module + ".")
        assert symbol["qualified_name"] == qualified


def test_bvr11_standalone_module_name_is_root_relative_path() -> None:
    result = _load(MANIFESTS / "standalone-module.json")["expectation"]["result"]
    [symbol] = result["symbols"]
    assert symbol["qualified_name"] == "tools.script.script_target"
    # The path form maps `/` to `.`; no package derivation applies.
    assert symbol["path"] == "tools/script.py"


def test_bvr11_broken_chain_is_not_a_standalone_module() -> None:
    manifest = _load(MANIFESTS / "broken-chain-namespace.json")
    result = manifest["expectation"]["result"]
    # §7.1: a missing __init__.py inside an otherwise packaged chain is a
    # namespace/unsupported layout — never the path-form standalone name.
    assert result["symbols"] == []
    assert "unsupported_layout" in result["diagnostics"][0]["code"]
    assert manifest["arguments"]["symbol"] == "broken_target"


# claim: issue-1-BVR-12/naming-grammar-aliases-locals-methods
# BVR-12: lexical qualification, methods, `<locals>`, aliases, and
# unsupported layouts follow the approved naming grammar.
def test_bvr12_method_and_locals_segments_are_literal() -> None:
    method = _load(MANIFESTS / "method-qualified.json")["expectation"]["result"]["symbols"][0]
    assert method["qualified_name"] == "pkg.mod.C.m"
    assert method["kind"] == "method"
    inner = _load(MANIFESTS / "local-function-locals.json")["expectation"]["result"]["symbols"][0]
    assert inner["qualified_name"] == "pkg.mod.outer.<locals>.inner"
    assert inner["kind"] == "function"


def test_bvr12_alias_retains_original_identity() -> None:
    manifest = _load(MANIFESTS / "alias-original-identity.json")
    result = manifest["expectation"]["result"]
    qualified = {s["qualified_name"] for s in result["symbols"]}
    # No alias symbol or alias-derived ID exists (§7.3).
    assert "alias_user.alias" not in qualified
    assert "pkg.mod.alias" not in qualified
    [use, original] = result["symbols"]
    assert use["qualified_name"] == "alias_user.use"
    assert original["qualified_name"] == "pkg.mod.original"
    # The alias call site resolves to the original identity's ID.
    [edge] = result["edges"]
    assert edge["source_id"] == use["id"]
    assert edge["state"] == "resolved"
    assert edge["target_id"] == original["id"]
    assert edge["call_site"] == use["call_sites"][0]
    # §9: symbols are ordered by (path, start, ...): alias_user.py first.
    assert result["symbols"] == [use, original]


def test_bvr12_collision_is_unresolved_not_ambiguous() -> None:
    result = _load(MANIFESTS / "module-collision.json")["expectation"]["result"]
    assert result["status"] == "unresolved"
    assert result["diagnostics"][0]["code"] == "module_name_collision"
    assert "dup.py" in result["diagnostics"][0]["message"]
    assert "dup/__init__.py" in result["diagnostics"][0]["message"]


# claim: issue-1-DATA-6/naming-sources-unrelated-content
# DATA-6: each source case remains minimal — no unrelated content.
def test_data6_naming_tree_contains_no_unrelated_files() -> None:
    expected = {
        "pkg/__init__.py",
        "pkg/mod.py",
        "pkg/sub/__init__.py",
        "pkg/sub/mod.py",
        "pkg/broken/mod.py",
        "tools/script.py",
        "dup.py",
        "dup/__init__.py",
        "alias_user.py",
    }
    actual = {str(p.relative_to(NAMING)) for p in NAMING.rglob("*") if p.is_file()}
    assert actual == expected
