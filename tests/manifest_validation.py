"""Contract-only manifest validation foundation (unit-004).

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


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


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
    _require(isinstance(reviewed_by, str) and reviewed_by, "migration manifest needs a review record")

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
