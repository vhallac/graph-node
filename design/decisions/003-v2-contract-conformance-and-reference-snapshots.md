# 003 — V2 contract conformance and reference snapshots

**Status:** proposed

## Context

V1 goldens are normative exact expectations, but downstream implementations
need explicit version selection and must not treat arbitrary diagnostic prose
or reference output as conformance requirements. A V1-to-V2 migration must
preserve prior data and account for every intended delta.

## Decision

Use explicit `(schema_version, query_version)` pairs, preserving V1 `(1,1)` and
selecting V2 `(2,2)` as the target. Keep contract-conformance expectations
separate from non-normative reference diagnostic projections. V2 structured
fields, identity, call sites, kind, ordering, and canonicalization remain
normative; message and explanation prose are non-normative. Diagnostic
projections pin their own exact projected values (exit, diagnostics, and
error, including prose and array order) with an RFC 8785 canonical digest, but
carry no framed-output digest and do not require cross-implementation byte or
digest equality when only prose differs. Require a reviewed per-fixture
manifest of every semantic and byte delta and unchanged prior V1 data. The
manifest's `review_outcome` is a single explicit approved value
(`approved (operator review)`); any other outcome is invalid.

## Consequences

Downstream implementers can assess conformance from the published contract and
corpus alone. V1 consumers retain their prior expectations. Implementations
may differ in non-normative prose and tie-class order without failing V2
conformance; migrations require complete review records.

## Amendment (PR 9 review round 1, F5)

The published V2 artifact is an exact **diagnostic projection** (exit,
projected diagnostics, projected error), not a full reference-output/§12
snapshot. Projection artifacts carry only an RFC 8785 canonical SHA-256 over
the exact projected value; no framed-output digest is claimed for them. The
artifact is `tests/synthetic/v2/diagnostic-projection-vectors.json` with
`diagnostic_projections` entries validated by
`validate_v2_diagnostic_projections`.

## Enforced by

bug-lock test | `tests/test_manifest_contract.py`, `tests/test_canonical_vectors.py`, `tests/test_corpus_contract.py`, and the related V2 contract tests
