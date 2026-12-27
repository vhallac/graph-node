"""Contract-only manifest validation foundation.

Validates version-selected behavioral case manifests against the normative
rules in design/cli-json-contract.md §4 (explicit schema/query versions),
§6 (exits), §11 (diagnostics), and §14 (goldens, version selection, and
migration). No runtime CLI or resolver behavior is implemented or executed;
expectations are contract-derived data only.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
STATUS_ENUM = {"ok", "unresolved", "dynamic", "ambiguous", "incomplete"}
EXIT_VALUES = {0, 1, 2}
EXPECTATION_KINDS = {"golden", "negative", "explicit-exclusion"}


class ManifestError(ValueError):
    """A case manifest or migration manifest violates the contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ManifestError(message)


# §14: exactly one review outcome approves a migration manifest; every other
# value (for example rejected or pending) is invalid.
APPROVED_MIGRATION_OUTCOME = "approved (operator review)"


_RFC8785_SAFE_MAX = 2**53 - 1
_RFC8785_ESCAPES = {
    '"': '\\"',
    "\\": "\\\\",
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}


def _rfc8785_string(value: str) -> str:
    parts = []
    for char in value:
        if char in _RFC8785_ESCAPES:
            parts.append(_RFC8785_ESCAPES[char])
        elif ord(char) < 0x20:
            parts.append(f"\\u{ord(char):04x}")
        else:
            parts.append(char)
    return '"' + "".join(parts) + '"'


def _rfc8785(value: Any) -> str:
    """Serialize the JSON subset used by the contract as raw RFC 8785."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if value is None:
        return "null"
    if isinstance(value, str):
        return _rfc8785_string(value)
    if isinstance(value, int):
        _require(
            -_RFC8785_SAFE_MAX <= value <= _RFC8785_SAFE_MAX,
            "RFC 8785 integer is outside the interoperable safe range",
        )
        return str(value)
    if isinstance(value, list):
        return "[" + ",".join(_rfc8785(item) for item in value) + "]"
    if isinstance(value, dict):
        _require(all(isinstance(key, str) for key in value), "RFC 8785 keys must be strings")
        keys = sorted(value, key=lambda key: key.encode("utf-16-be"))
        return "{" + ",".join(
            _rfc8785_string(key) + ":" + _rfc8785(value[key]) for key in keys
        ) + "}"
    raise TypeError(f"not JSON: {type(value)}")


def _rfc8785_sha256(value: Any) -> str:
    return hashlib.sha256(_rfc8785(value).encode("utf-8")).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _explicit_int(value: Any) -> bool:
    """True only for a real JSON integer; booleans and floats are excluded."""
    return isinstance(value, int) and not isinstance(value, bool)


def _require_explicit_v2_versions(document: dict[str, Any], label: str) -> None:
    """Strict (2,2) selection: explicit integers, never bool or float (§14)."""
    _require(
        _explicit_int(document.get("schema_version"))
        and _explicit_int(document.get("query_version")),
        f"{label} versions must be explicit integers",
    )
    _require(
        document["schema_version"] == 2 and document["query_version"] == 2,
        f"{label} require explicit (2,2) versions",
    )


def validate_case(manifest: dict[str, Any]) -> None:
    """Validate one version-selected behavioral case manifest (DATA-3, SC-3)."""
    # Explicit, unambiguous version selection (§14); never implicit. Checked
    # before the required-components inventory so ambiguous versions are
    # reported as such.
    _require(
        isinstance(manifest.get("schema_version"), int)
        and not isinstance(manifest.get("schema_version"), bool),
        "schema_version must be an explicit integer",
    )
    _require(
        isinstance(manifest.get("query_version"), int)
        and not isinstance(manifest.get("query_version"), bool),
        "query_version must be an explicit integer",
    )

    required = {
        "case_id",
        "schema_version",
        "query_version",
        "source",
        "arguments",
        "expectation",
    }
    missing = sorted(required - manifest.keys())
    _require(not missing, f"case manifest missing required components: {missing}")

    _require(
        isinstance(manifest["source"], str) and manifest["source"],
        "source must identify a minimal source file",
    )
    _require(
        isinstance(manifest["arguments"], dict),
        "arguments must be an object (root, symbol, depth as resolved)",
    )
    _require(
        isinstance(manifest["case_id"], str) and manifest["case_id"],
        "case_id must be a non-empty string",
    )

    expectation = manifest["expectation"]
    _require(isinstance(expectation, dict), "expectation must be an object")
    kind = expectation.get("kind")
    _require(
        kind in EXPECTATION_KINDS,
        f"expectation.kind must be one of {sorted(EXPECTATION_KINDS)}",
    )

    if kind in {"golden", "negative"}:
        # Independent contract-derived expectations with negative assertions
        # (SC-4); a behavior without an assertion or explicit exclusion is
        # rejected (EXT-6).
        has_payload = expectation.get("result") is not None or expectation.get("error") is not None
        _require(has_payload, "golden/negative expectation needs result or error payload")
        negatives = expectation.get("negative_assertions")
        _require(
            isinstance(negatives, list) and negatives,
            "golden/negative expectation requires independent negative_assertions",
        )
        _require(
            isinstance(expectation.get("exit"), int)
            and not isinstance(expectation["exit"], bool)
            and expectation["exit"] in EXIT_VALUES,
            f"exit must be one of {sorted(EXIT_VALUES)}",
        )
        _require(
            isinstance(expectation.get("diagnostics"), list),
            "diagnostics must be an array",
        )
        result = expectation.get("result")
        if result is not None:
            _require(isinstance(result, dict), "result must be a contract-shaped object")
            _require(
                result.get("status") in STATUS_ENUM,
                "result.status must be a §4 status enum value",
            )
            for field in ("schema_version", "query_version"):
                _require(
                    _explicit_int(result.get(field)),
                    f"result.{field} must be an explicit integer",
                )
            _require(
                (result["schema_version"], result["query_version"])
                == (manifest["schema_version"], manifest["query_version"]),
                "nested result versions must match the case envelope",
            )
        for diag in expectation["diagnostics"]:
            _require(
                isinstance(diag, dict)
                and {"code", "message", "path", "start", "end"} <= diag.keys(),
                "each diagnostic carries code, message, path, start, end (§5/§11)",
            )
    else:
        # Explicit exclusion must carry its review record (EXT-6).
        _require(
            isinstance(expectation.get("reviewed_by"), str) and expectation["reviewed_by"],
            "explicit-exclusion requires reviewed_by",
        )

    # Deterministic-byte expectation (DATA-3, §12/§13): framing bytes are
    # separate from canonical hash bytes and each coverage has one format.
    det = expectation.get("deterministic_bytes")
    _require(isinstance(det, dict), "deterministic_bytes expectation is required")
    _require(
        isinstance(det.get("sha256"), str) and SHA256_RE.match(det["sha256"]),
        "deterministic_bytes.sha256 must be a lowercase sha-256 hex digest",
    )
    _require(
        (det.get("format"), det.get("covers"))
        in {
            ("compact-utf8-single-lf", "framed-output"),
            ("rfc8785", "canonical-bytes"),
        },
        "deterministic_bytes.format/covers must pair compact-utf8-single-lf "
        "with framed-output or rfc8785 with canonical-bytes (§12/§13)",
    )
    # Rederive the digest over the exact expected payload according to covers;
    # a stale digest is invalid (§12/§13). Explicit exclusions carry no payload.
    if expectation.get("kind") not in {"golden", "negative"}:
        return
    payload = expectation.get("result")
    if payload is None:
        payload = expectation.get("error")
    _require(
        payload is not None,
        "deterministic_bytes requires a result or error payload to cover",
    )
    rederived = (
        framed_bytes_sha256(payload)
        if det["covers"] == "framed-output"
        else _rfc8785_sha256(payload)
    )
    _require(
        det["sha256"] == rederived,
        "deterministic_bytes.sha256 must match the rederived digest of the expected payload",
    )


def validate_migration(
    draft: dict[str, Any],
    prior_cases: dict[str, Any],
    changed_cases: dict[str, Any],
) -> None:
    """Validate a (synthetic) requirement-change migration manifest (§14, EXT-5).

    A requirement change is accepted only when the contract and affected
    goldens change together, the appropriate version advances, a reviewed
    per-fixture manifest lists every intended delta, and prior-version data
    and unlisted behavior remain unchanged.
    """
    _require(draft.get("contract_changed") is True, "contract must change with goldens")
    _require(
        isinstance(draft.get("goldens_changed"), list) and draft["goldens_changed"],
        "affected goldens must change in the same review",
    )
    reviewed_by = draft.get("reviewed_by")
    _require(
        isinstance(reviewed_by, str) and reviewed_by,
        "migration manifest needs a review record",
    )

    _require(
        isinstance(draft.get("from_version"), int) and isinstance(draft.get("to_version"), int),
        "from_version/to_version must be explicit integers",
    )
    _require(
        draft["to_version"] > draft["from_version"],
        "the appropriate version must advance",
    )

    deltas = draft.get("deltas")
    _require(isinstance(deltas, list) and deltas, "every intended delta must be listed")

    # Prior-version corpora are preserved unchanged (§14): a case not listed
    # in goldens_changed must be identical between prior and changed corpora.
    for case_id in set(prior_cases) - set(draft["goldens_changed"]):
        _require(
            prior_cases[case_id] == changed_cases.get(case_id),
            f"prior-version data for {case_id} must remain unchanged",
        )

    changed_ids = set(changed_cases)
    # Every changed fixture must have a per-fixture delta entry naming it.
    for case_id in changed_ids:
        _require(
            any(isinstance(d, str) and d.startswith(f"{case_id}:") for d in deltas),
            f"every intended delta must be listed; {case_id} has no delta entry",
        )
    # Unlisted behavior remains unchanged (§14): a delta naming a fixture that
    # did not change describes a rewrite of prior behavior.
    for delta in deltas:
        _require(
            isinstance(delta, str)
            and any(delta.startswith(f"{case_id}:") for case_id in changed_ids),
            "unlisted behavior remains unchanged; "
            f"delta entry does not match a changed fixture: {delta!r}",
        )
    _require(
        set(draft["goldens_changed"]) == changed_ids,
        "listed deltas must match exactly the changed fixtures",
    )


def _version_pair(value: Any, field: str) -> tuple[int, int]:
    """Return an explicit ``(schema_version, query_version)`` pair."""
    _require(isinstance(value, dict), f"{field} must be an explicit version object")
    _require(
        set(value) == {"schema_version", "query_version"},
        f"{field} must contain exactly schema_version and query_version",
    )
    schema_version = value["schema_version"]
    query_version = value["query_version"]
    _require(
        isinstance(schema_version, int)
        and not isinstance(schema_version, bool)
        and isinstance(query_version, int)
        and not isinstance(query_version, bool),
        f"{field} versions must be explicit integers",
    )
    return schema_version, query_version


def _case_version_pair(case: Any, field: str) -> tuple[int, int]:
    _require(isinstance(case, dict), f"{field} must be an object")
    return _version_pair(
        {
            "schema_version": case.get("schema_version"),
            "query_version": case.get("query_version"),
        },
        field,
    )


def validate_v2_selection(prior_version: Any, target_version: Any) -> None:
    """Validate the approved explicit V1 prior and V2 target selection."""
    prior = _version_pair(prior_version, "prior_version")
    target = _version_pair(target_version, "target_version")
    _require(prior == (1, 1), "prior corpus must be explicitly V1 (1,1)")
    _require(target == (2, 2), "target corpus must be explicitly V2 (2,2)")


def validate_v2_migration(
    draft: dict[str, Any],
    prior_cases: dict[str, Any],
    changed_cases: dict[str, Any],
    prior_bytes: dict[str, bytes],
    changed_bytes: dict[str, bytes],
) -> None:
    """Validate a synthetic V1-to-V2 migration and its per-fixture deltas.

    A record that remains V1 must be unchanged semantically and byte-for-byte.
    A changed or added target record must be explicitly V2 and have matching
    semantic and byte delta entries. The byte mappings make byte-only deltas
    observable instead of inferring them from parsed JSON equality.
    """
    validate_v2_selection(draft.get("prior_version"), draft.get("target_version"))
    _require(draft.get("contract_changed") is True, "contract must change with goldens")
    goldens_changed = draft.get("goldens_changed")
    _require(
        isinstance(goldens_changed, list)
        and goldens_changed
        and all(isinstance(fixture, str) and fixture for fixture in goldens_changed)
        and len(set(goldens_changed)) == len(goldens_changed),
        "affected goldens must be a non-empty list of unique fixture IDs",
    )
    reviewed_by = draft.get("reviewed_by")
    _require(
        isinstance(reviewed_by, str) and reviewed_by,
        "migration manifest needs a review record",
    )
    review_outcome = draft.get("review_outcome")
    _require(
        isinstance(review_outcome, str) and review_outcome,
        "migration manifest needs a review outcome",
    )
    _require(
        review_outcome == APPROVED_MIGRATION_OUTCOME,
        "migration review outcome must be the single approved outcome "
        f"'{APPROVED_MIGRATION_OUTCOME}'",
    )

    deltas = draft.get("deltas")
    _require(isinstance(deltas, list) and deltas, "every intended delta must be listed")
    entries: dict[str, dict[str, Any]] = {}
    for delta in deltas:
        _require(
            isinstance(delta, dict) and set(delta) == {"fixture", "semantic", "bytes"},
            "each delta must contain exactly fixture, semantic, and bytes",
        )
        fixture = delta["fixture"]
        _require(
            isinstance(fixture, str) and fixture and fixture not in entries,
            "delta fixture IDs must be unique non-empty strings",
        )
        for field in ("semantic", "bytes"):
            _require(
                isinstance(delta[field], list)
                and all(isinstance(item, str) and item for item in delta[field]),
                f"delta {field} must be a list of non-empty strings",
            )
        entries[fixture] = delta

    prior_ids = set(prior_cases)
    changed_ids = set(changed_cases)
    missing_prior = sorted(prior_ids - changed_ids)
    _require(not missing_prior, f"prior-version data must remain present: {missing_prior}")
    _require(set(prior_bytes) == prior_ids, "prior byte corpus must cover every prior fixture")
    _require(
        set(changed_bytes) == changed_ids,
        "target byte corpus must cover every target fixture",
    )

    actual_deltas: dict[str, tuple[bool, bool]] = {}
    for fixture in sorted(changed_ids):
        target_case = changed_cases[fixture]
        target_pair = _case_version_pair(target_case, f"target case {fixture}")
        if fixture in prior_cases:
            prior_pair = _case_version_pair(prior_cases[fixture], f"prior case {fixture}")
            _require(prior_pair == (1, 1), f"prior case {fixture} must be V1 (1,1)")
            semantic_delta = prior_cases[fixture] != target_case
            byte_delta = prior_bytes[fixture] != changed_bytes[fixture]
            if target_pair == (1, 1):
                _require(
                    not semantic_delta and not byte_delta,
                    f"prior-version data for {fixture} must remain unchanged",
                )
            else:
                _require(
                    target_pair == (2, 2),
                    f"target case {fixture} must be explicitly V2 (2,2)",
                )
        else:
            _require(
                target_pair == (2, 2),
                f"target case {fixture} must be explicitly V2 (2,2)",
            )
            semantic_delta = True
            byte_delta = True
        if semantic_delta or byte_delta:
            actual_deltas[fixture] = (semantic_delta, byte_delta)

    _require(
        set(goldens_changed) == set(actual_deltas),
        "listed goldens must match exactly the changed fixtures",
    )
    _require(
        set(entries) == set(actual_deltas),
        "every semantic or byte delta must be listed; unlisted behavior remains unchanged",
    )
    for fixture, (semantic_delta, byte_delta) in actual_deltas.items():
        entry = entries[fixture]
        _require(
            bool(entry["semantic"]) == semantic_delta,
            f"semantic delta for {fixture} must be listed accurately",
        )
        _require(
            bool(entry["bytes"]) == byte_delta,
            f"byte delta for {fixture} must be listed accurately",
        )


V2_GRAMMAR_PINS = {
    "tree-sitter": "0.27.0",
    "tree-sitter-python": "0.25.0",
}
V2_PYTHON_KIND_MAPPING = {
    "decorated_definition": "unwrap",
    "class_definition": "class",
    "function_definition": {"class_block": "method", "other": "function"},
}


def validate_v2_kind_vectors(document: dict[str, Any]) -> None:
    """Validate the published V2 Python pins, mapping, and vector envelope."""
    _require(isinstance(document, dict), "V2 kind vector document must be an object")
    _require_explicit_v2_versions(document, "V2 kind vectors")
    _require(document.get("language") == "python", "V2 kind vectors must be Python")
    _require(
        document.get("grammar") == V2_GRAMMAR_PINS,
        "V2 grammar versions must be explicitly pinned",
    )
    _require(
        document.get("mapping") == V2_PYTHON_KIND_MAPPING,
        "V2 Python node-to-kind mapping must be explicitly pinned",
    )
    vectors = document.get("vectors")
    _require(isinstance(vectors, list) and vectors, "V2 kind vectors must be a non-empty list")
    required = {
        "name",
        "source",
        "symbol",
        "qualified_name",
        "path",
        "kind",
        "start",
        "id",
    }
    names = set()
    for vector in vectors:
        _require(
            isinstance(vector, dict) and set(vector) == required,
            "each V2 vector must contain exactly the kind/ID fields",
        )
        _require(
            isinstance(vector["name"], str) and vector["name"] and vector["name"] not in names,
            "V2 vector names must be unique non-empty strings",
        )
        names.add(vector["name"])
        for field in ("source", "symbol", "qualified_name", "path"):
            _require(
                isinstance(vector[field], str) and vector[field],
                f"V2 vector {field} must be a non-empty string",
            )
        _require(vector["kind"] in {"class", "method", "function"}, "invalid V2 kind")
        _require(
            isinstance(vector["id"], str) and SHA256_RE.fullmatch(vector["id"]),
            "V2 vector ID must be a lowercase SHA-256 hex digest",
        )
        start = vector["start"]
        _require(
            isinstance(start, dict)
            and set(start) == {"row", "col", "offset"}
            and all(
                isinstance(start[key], int)
                and not isinstance(start[key], bool)
                and start[key] >= 0
                for key in start
            ),
            "V2 vector start must contain non-negative integer row, col, and offset",
        )


def _validate_v2_location(value: Any, field: str) -> None:
    _require(
        isinstance(value, dict) and set(value) == {"path", "start", "end"},
        f"{field} must be a location object",
    )
    _require(
        isinstance(value["path"], str) and value["path"],
        f"{field}.path must be a non-empty string",
    )
    for boundary in ("start", "end"):
        point = value[boundary]
        _require(
            isinstance(point, dict) and set(point) == {"row", "col", "offset"},
            f"{field}.{boundary} must contain row, col, and offset",
        )
        _require(
            all(
                isinstance(point[key], int)
                and not isinstance(point[key], bool)
                and point[key] >= 0
                for key in point
            ),
            f"{field}.{boundary} coordinates must be non-negative integers",
        )


def validate_v2_reference_vectors(document: dict[str, Any]) -> None:
    """Validate V2 resolved/uncertain reference ownership and retention."""
    _require(isinstance(document, dict), "V2 reference vectors must be an object")
    _require_explicit_v2_versions(document, "V2 reference vectors")
    symbols = document.get("symbols")
    _require(isinstance(symbols, list) and symbols, "V2 symbols must be a non-empty list")
    symbol_ids: set[str] = set()
    for symbol in symbols:
        _require(
            isinstance(symbol, dict) and set(symbol) == {"symbol", "id", "call_sites"},
            "each V2 symbol must contain exactly symbol, id, and call_sites",
        )
        _require(
            isinstance(symbol["symbol"], str) and symbol["symbol"],
            "V2 symbol names must be non-empty strings",
        )
        symbol_id = symbol["id"]
        _require(
            isinstance(symbol_id, str) and SHA256_RE.fullmatch(symbol_id),
            "V2 symbol IDs must be lowercase SHA-256 hex digests",
        )
        _require(symbol_id not in symbol_ids, "V2 symbol IDs must be unique")
        symbol_ids.add(symbol_id)
        _require(isinstance(symbol["call_sites"], list), "V2 call_sites must be arrays")
        for site in symbol["call_sites"]:
            _validate_v2_location(site, f"V2 symbol {symbol_id} call site")

    references = document.get("references")
    _require(
        isinstance(references, list) and references,
        "V2 references must be a non-empty list",
    )
    reference_names: set[str] = set()
    for reference in references:
        _require(
            isinstance(reference, dict) and set(reference) == {"name", "edge", "diagnostic"},
            "each V2 reference must contain exactly name, edge, and diagnostic",
        )
        name = reference["name"]
        _require(
            isinstance(name, str) and name and name not in reference_names,
            "V2 reference names must be unique non-empty strings",
        )
        reference_names.add(name)
        edge = reference["edge"]
        _require(
            isinstance(edge, dict)
            and set(edge) == {"source_id", "state", "target_id", "call_site"},
            f"reference {name} must retain its edge representation",
        )
        _require(
            isinstance(edge["source_id"], str) and edge["source_id"] in symbol_ids,
            f"reference {name} source_id must identify a published symbol",
        )
        state = edge["state"]
        _require(
            isinstance(state, str) and state in {"resolved", "ambiguous", "unresolved", "dynamic"},
            f"reference {name} has an invalid resolution state",
        )
        _validate_v2_location(edge["call_site"], f"reference {name} call_site")
        if state == "resolved":
            _require(
                isinstance(edge["target_id"], str) and edge["target_id"] in symbol_ids,
                f"resolved reference {name} must identify its target symbol",
            )
        else:
            _require(
                edge["target_id"] is None,
                f"uncertain reference {name} target_id must be null",
            )
            diagnostic = reference["diagnostic"]
            _require(
                isinstance(diagnostic, dict)
                and set(diagnostic) == {"code", "message", "path", "start", "end"},
                f"uncertain reference {name} must retain its diagnostic",
            )
            _require(
                diagnostic["code"] == f"{state}_reference",
                f"uncertain reference {name} diagnostic code must match its state",
            )
            _require(
                isinstance(diagnostic["message"], str) and diagnostic["message"],
                f"uncertain reference {name} diagnostic message must be non-empty",
            )
            _require(
                all(
                    diagnostic[key] == edge["call_site"][key]
                    for key in ("path", "start", "end")
                ),
                f"uncertain reference {name} diagnostic must retain its call-site location",
            )

        actual_owners = [
            symbol["id"]
            for symbol in symbols
            for site in symbol["call_sites"]
            if site == edge["call_site"]
        ]
        if state == "resolved":
            _require(
                actual_owners == [edge["target_id"]],
                f"resolved incoming reference {name} must appear only in target call_sites",
            )
        else:
            _require(
                not actual_owners,
                f"uncertain reference {name} must not appear in any call_sites",
            )


def _validate_v2_diagnostic(diagnostic: Any, field: str) -> None:
    required = {"code", "message", "path", "start", "end"}
    allowed = required | {"explanation"}
    _require(
        isinstance(diagnostic, dict)
        and required <= diagnostic.keys()
        and set(diagnostic) <= allowed,
        f"{field} must retain the V2 diagnostic schema",
    )
    for key in ("code", "message"):
        _require(
            isinstance(diagnostic[key], str) and diagnostic[key],
            f"{field}.{key} must be a non-empty string",
        )
    if "explanation" in diagnostic:
        _require(
            isinstance(diagnostic["explanation"], str),
            f"{field}.explanation must be a string",
        )

    path = diagnostic["path"]
    start = diagnostic["start"]
    end = diagnostic["end"]
    if path is None:
        _require(start is None and end is None, f"{field} query-level location must be null")
        return
    _require(isinstance(path, str) and path, f"{field}.path must be a non-empty string or null")
    if start is None or end is None:
        _require(start is None and end is None, f"{field} location span must be null or complete")
        return
    _validate_v2_location({"path": path, "start": start, "end": end}, field)


def _validate_v2_error(error: Any, field: str) -> None:
    required = {"kind", "code", "message"}
    allowed = required | {"explanation"}
    _require(
        isinstance(error, dict) and required <= error.keys() and set(error) <= allowed,
        f"{field} must retain the V2 error schema",
    )
    _require(
        error["kind"] in {"usage", "operational"},
        f"{field}.kind must be usage or operational",
    )
    for key in ("code", "message"):
        _require(
            isinstance(error[key], str) and error[key],
            f"{field}.{key} must be a non-empty string",
        )
    if "explanation" in error:
        _require(
            isinstance(error["explanation"], str),
            f"{field}.explanation must be a string",
        )


def _v2_error_identity(error: dict[str, Any] | None) -> str | None:
    if error is None:
        return None
    return json.dumps(
        {key: error[key] for key in ("kind", "code")},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def _v2_position_sort_key(position: dict[str, Any] | None) -> tuple:
    """Null-first (row, col, offset) positional ordering (§11.2)."""
    if position is None:
        return (0,)
    return (1, position["row"], position["col"], position["offset"])


def _v2_diagnostic_sort_key(diagnostic: dict[str, Any]) -> tuple:
    path = diagnostic["path"]
    return (
        (0,) if path is None else (1, path),
        _v2_position_sort_key(diagnostic["start"]),
        _v2_position_sort_key(diagnostic["end"]),
        diagnostic["code"],
    )


def _v2_diagnostic_identity(diagnostic: dict[str, Any]) -> str:
    return json.dumps(
        {key: diagnostic[key] for key in ("code", "path", "start", "end")},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def validate_v2_diagnostic_vectors(document: dict[str, Any]) -> None:
    """Validate V2 prose equivalence and non-normative diagnostic ties."""
    _require(isinstance(document, dict), "V2 diagnostic vectors must be an object")
    _require_explicit_v2_versions(document, "V2 diagnostic vectors")

    cases = document.get("equivalence_cases")
    _require(isinstance(cases, list) and cases, "V2 equivalence cases must be a non-empty list")
    names: set[str] = set()
    for case in cases:
        _require(
            isinstance(case, dict) and set(case) == {"name", "left", "right"},
            "each V2 equivalence case must contain exactly name, left, and right",
        )
        name = case["name"]
        _require(
            isinstance(name, str) and name and name not in names,
            "V2 equivalence case names must be unique non-empty strings",
        )
        names.add(name)
        outputs = []
        for side in ("left", "right"):
            output = case[side]
            _require(
                isinstance(output, dict) and set(output) == {"exit", "diagnostics", "error"},
                f"V2 equivalence {name} {side} must contain exit, diagnostics, and error",
            )
            exit_value = output["exit"]
            _require(
                isinstance(exit_value, int)
                and not isinstance(exit_value, bool)
                and exit_value in EXIT_VALUES,
                f"V2 equivalence {name} has an invalid exit",
            )
            diagnostics = output["diagnostics"]
            _require(
                isinstance(diagnostics, list),
                f"V2 equivalence {name} diagnostics must be arrays",
            )
            error = output["error"]
            if error is not None:
                _validate_v2_error(error, f"V2 equivalence {name} {side} error")
                _require(
                    not diagnostics,
                    f"V2 equivalence {name} stderr error must not have result diagnostics",
                )
            for index, diagnostic in enumerate(diagnostics):
                _validate_v2_diagnostic(
                    diagnostic, f"V2 equivalence {name} {side} diagnostic {index}"
                )
            keys = [_v2_diagnostic_sort_key(diagnostic) for diagnostic in diagnostics]
            _require(
                keys == sorted(keys),
                f"V2 equivalence {name} must use normative diagnostic ordering",
            )
            outputs.append(output)
        _require(
            outputs[0]["exit"] == outputs[1]["exit"],
            f"V2 equivalence {name} must preserve exit",
        )
        _require(
            sorted(_v2_diagnostic_identity(d) for d in outputs[0]["diagnostics"])
            == sorted(_v2_diagnostic_identity(d) for d in outputs[1]["diagnostics"]),
            f"V2 equivalence {name} must preserve normative diagnostic fields",
        )
        _require(
            _v2_error_identity(outputs[0]["error"])
            == _v2_error_identity(outputs[1]["error"]),
            f"V2 equivalence {name} must preserve normative error fields",
        )

    tie_classes = document.get("tie_classes")
    _require(
        isinstance(tie_classes, list) and tie_classes,
        "V2 tie classes must be a non-empty list",
    )
    tie_names: set[str] = set()
    for tie in tie_classes:
        _require(
            isinstance(tie, dict)
            and set(tie) == {"name", "sort_key", "required_order", "diagnostics"},
            "each V2 tie class must contain name, sort_key, required_order, and diagnostics",
        )
        name = tie["name"]
        _require(
            isinstance(name, str) and name and name not in tie_names,
            "V2 tie-class names must be unique non-empty strings",
        )
        tie_names.add(name)
        _require(
            tie["sort_key"] == ["path", "start", "end", "code"],
            "V2 normative diagnostic sort key must exclude message",
        )
        _require(
            tie["required_order"] is False,
            "V2 tie classes must not require cross-implementation order",
        )
        diagnostics = tie["diagnostics"]
        _require(
            isinstance(diagnostics, list) and diagnostics,
            "V2 tie-class diagnostics must be non-empty",
        )
        for index, diagnostic in enumerate(diagnostics):
            _validate_v2_diagnostic(diagnostic, f"V2 tie class {name} diagnostic {index}")
        identities = {_v2_diagnostic_identity(diagnostic) for diagnostic in diagnostics}
        _require(
            len(identities) == 1,
            f"V2 tie class {name} must differ only in non-normative fields",
        )


def _validate_v2_snapshot_output(output: Any, field: str) -> None:
    _require(
        isinstance(output, dict) and set(output) == {"exit", "diagnostics", "error"},
        f"{field} must contain exactly exit, diagnostics, and error",
    )
    exit_value = output["exit"]
    _require(
        isinstance(exit_value, int)
        and not isinstance(exit_value, bool)
        and exit_value in EXIT_VALUES,
        f"{field} has an invalid exit",
    )
    diagnostics = output["diagnostics"]
    _require(isinstance(diagnostics, list), f"{field} diagnostics must be an array")
    error = output["error"]
    if error is not None:
        _validate_v2_error(error, f"{field} error")
        _require(not diagnostics, f"{field} stderr error must not have result diagnostics")
    for index, diagnostic in enumerate(diagnostics):
        _validate_v2_diagnostic(diagnostic, f"{field} diagnostic {index}")
    keys = [_v2_diagnostic_sort_key(diagnostic) for diagnostic in diagnostics]
    _require(keys == sorted(keys), f"{field} must use normative diagnostic ordering")


def validate_v2_diagnostic_projections(document: dict[str, Any]) -> None:
    """Validate separate V2 conformance expectations and exact diagnostic projections (§18)."""
    _require(isinstance(document, dict), "V2 diagnostic projection document must be an object")
    _require(
        set(document)
        == {
            "schema_version",
            "query_version",
            "conformance_expectations",
            "diagnostic_projections",
        },
        "V2 diagnostic projection document has an invalid artifact layout",
    )
    _require_explicit_v2_versions(document, "V2 diagnostic projections")

    conformance = document["conformance_expectations"]
    conformance_fields = {
        "kind",
        "normative",
        "normative_fields",
        "error_normative_fields",
        "sort_key",
        "tie_order_required",
        "cross_implementation_output_bytes_required",
        "cross_implementation_digest_required",
    }
    _require(
        isinstance(conformance, dict) and set(conformance) == conformance_fields,
        "V2 conformance expectations have an invalid schema",
    )
    _require(
        conformance["kind"] == "contract-conformance" and conformance["normative"] is True,
        "V2 conformance expectations must be normative contract-conformance",
    )
    _require(
        conformance["normative_fields"] == ["exit", "code", "path", "start", "end"],
        "V2 conformance must retain normative diagnostic fields",
    )
    _require(
        conformance["error_normative_fields"] == ["kind", "code"],
        "V2 conformance must retain normative error fields",
    )
    _require(
        conformance["sort_key"] == ["path", "start", "end", "code"],
        "V2 normative diagnostic sort key must exclude message",
    )
    _require(
        conformance["tie_order_required"] is False,
        "V2 conformance must not require cross-implementation tie order",
    )
    _require(
        conformance["cross_implementation_output_bytes_required"] is False,
        "V2 conformance must not require cross-implementation output-byte equality",
    )
    _require(
        conformance["cross_implementation_digest_required"] is False,
        "V2 conformance must not require cross-implementation digest equality",
    )

    projections = document["diagnostic_projections"]
    _require(
        isinstance(projections, list) and projections,
        "V2 diagnostic projections must be a non-empty list",
    )
    names: set[str] = set()
    projection_fields = {
        "name",
        "normative",
        "output",
        "canonical_sha256",
    }
    for projection in projections:
        _require(
            isinstance(projection, dict) and set(projection) == projection_fields,
            "each V2 diagnostic projection must contain exactly its name, status, "
            "output, and canonical digest",
        )
        name = projection["name"]
        _require(
            isinstance(name, str) and name and name not in names,
            "V2 diagnostic projection names must be unique non-empty strings",
        )
        names.add(name)
        _require(
            projection["normative"] is False,
            "V2 diagnostic projections must be explicitly non-normative",
        )
        field = f"V2 diagnostic projection {name}"
        _validate_v2_snapshot_output(projection["output"], field)
        digest_field = "canonical_sha256"
        _require(
            isinstance(projection[digest_field], str)
            and SHA256_RE.fullmatch(projection[digest_field]),
            f"{field} {digest_field} must be a lowercase SHA-256 digest",
        )
        _require(
            projection["canonical_sha256"] == _rfc8785_sha256(projection["output"]),
            f"{field} canonical digest must hash the exact diagnostic projection value",
        )


# §14, EXT-1: a missing-answer draft marks each affected section
# `TBD — awaiting Qn` while the answer is outstanding and cannot be approved.
TBD_RE = re.compile(r"^TBD — awaiting Q\d+$")


def validate_missing_answer_draft(draft: dict[str, Any]) -> None:
    """Validate a synthetic missing-answer draft (§14, EXT-1)."""
    _require(
        draft.get("draft_kind") == "missing-answer",
        "draft must be a missing-answer draft",
    )
    sections = draft.get("affected_sections")
    _require(
        isinstance(sections, list) and sections,
        "a missing-answer draft must name its affected sections",
    )
    for section in sections:
        _require(isinstance(section, dict), "affected sections must be objects")
        _require(
            isinstance(section.get("section"), str) and section["section"],
            "each affected section must be named",
        )
        _require(
            isinstance(section.get("marker"), str) and TBD_RE.match(section["marker"]) is not None,
            "the affected section must be marked 'TBD — awaiting Qn' (§14, EXT-1)",
        )
    _require(
        draft.get("approved") is not True,
        "a baseline with an outstanding missing answer cannot be approved (EXT-1)",
    )


def baseline_freeze_blocked(drafts: list[dict[str, Any]]) -> bool:
    """A baseline freeze is blocked while any draft carries an outstanding
    TBD — awaiting Qn marker (§14, EXT-1)."""
    for draft in drafts:
        if not isinstance(draft, dict):
            continue
        if draft.get("draft_kind") != "missing-answer":
            continue
        sections = draft.get("affected_sections", [])
        if isinstance(sections, list) and any(
            isinstance(s, dict) and isinstance(s.get("marker"), str) and TBD_RE.match(s["marker"])
            for s in sections
        ):
            return True
    return False


def framed_bytes_sha256(value: dict[str, Any]) -> str:
    """Compact UTF-8 framing bytes with exactly one trailing LF (§12)."""
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256((payload + "\n").encode("utf-8")).hexdigest()
