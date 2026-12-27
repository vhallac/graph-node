# graph-node

`graph-node` will be a local code-indexing CLI that produces deterministic,
versioned JSON navigation records. Tree-sitter supplies syntax trees; a
separate resolver supplies conservative symbol identity and call edges.

## Design constraints

- Within an implementation, identical source snapshots, arguments, and pinned
  tool versions produce byte-identical output. V2 conformance does not require
  cross-implementation equality of non-normative prose or its digests.
- Definitions and call sites carry file names and source ranges.
- Resolution is conservative: uncertain edges are reported as `ambiguous`,
  `unresolved`, or `dynamic`, never guessed from textual similarity.
- Source trees remain read-only; any cache lives outside the repository and
  can be disabled.
- The deterministic core has no dependency on pi, model providers,
  credentials, or network access.
- Optional future LLM features may explain or inspect records, but cannot
  create or modify graph edges.

## Implementation language

The implementation language is **Python 3.12**. V2 Python parsing is pinned to
`tree-sitter==0.27.0` and `tree-sitter-python==0.25.0`; the same pins are
declared in `pyproject.toml`. Python is also convenient for golden fixtures and
optional future LLM integrations. Native grammar packaging and whole-repository
indexing performance are known trade-offs. The indexing phase will establish
performance budgets before optimization. The pinned parser and binding
versions are inputs to V2 kind and symbol-ID derivation.

TypeScript was considered for JavaScript-first support and pi integration;
Go and Rust were considered for deployment and performance. Those benefits do
not outweigh Python's iteration and integration advantages for the initial
roadmap.

## Roadmap

1. ~~Freeze the CLI and JSON contract and build a fixture/golden corpus.~~
   (V1 corpus under `tests/fixtures/manifests/`; additive V2 contract/corpus
   vectors under `tests/synthetic/`)
2. Deliver the deterministic Python vertical slice.
3. Add scope-, import-, and class-aware semantic resolution.
4. Generalize through JavaScript and TypeScript language adapters.
5. Add indexing, external caching, real-repository validation, and a
   compatibility wrapper.
6. Add optional LLM assistance as a separate, non-authoritative layer.

The repository is currently at the bootstrap stage; implementation is tracked
through the GitHub issues.

## Contract and validation

The normative CLI/JSON contract is
[design/cli-json-contract.md](design/cli-json-contract.md). It preserves V1
`(1,1)` behavior and additively defines V2 `(2,2)` records. Corpus selection is
explicit: V1 fixtures remain under `tests/fixtures/manifests/`, while V2
contract/corpus vectors are under `tests/synthetic/v2/` and
`tests/synthetic/migration/`. The reviewed V1-to-V2 manifest lists every
semantic and byte delta; prior V1 data remains byte-for-byte unchanged.

V2 conformance expectations are separate from reference-implementation
diagnostic projections. Structured schemas, codes, locations, exits, identity,
call sites, kind, ordering, and canonicalization are normative;
message/explanation prose and diagnostic projections are non-normative.
Diagnostic projections pin their own exact projected values with an RFC 8785
canonical digest (no framed-output digest), but cross-implementation byte or
digest equality is not required when only prose differs.

The corpus is validated by contract-only validators under `tests/` (run with
`python3 -m pytest`); expectations are never generated from resolver output. A
downstream implementer needs only the published contract and corpus, not
resolver internals or arbitrary prose.

## Development

Install [uv](https://docs.astral.sh/uv/) and Python 3.12 or newer. From the
repository root, create the managed environment and install the development
tools:

```sh
uv sync --extra dev
```

`uv` manages `.venv` automatically; no manual virtual-environment creation or
activation is needed. Run project tools through `uv run`:

```sh
uv run ruff check .
uv run python -m compileall -q src
uv run pytest
```

The test command applies once the vertical-slice test suite is added. After
changing dependencies, regenerate `uv.lock` with `uv lock` and commit it.

Project workflow and verification expectations are in [AGENTS.md](AGENTS.md).
Architectural choices are indexed in
[design/decisions/README.md](design/decisions/README.md).

## License

GNU General Public License v3.0 only. See [LICENSE](LICENSE).
