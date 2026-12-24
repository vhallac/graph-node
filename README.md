# graph-node

`graph-node` will be a local code-indexing CLI that produces deterministic,
versioned JSON navigation records. Tree-sitter supplies syntax trees; a
separate resolver supplies conservative symbol identity and call edges.

## Design constraints

- Identical source snapshots, arguments, and pinned tool versions produce
  byte-identical output.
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

The implementation language is **Python 3.12**. Its Tree-sitter bindings and
language grammar packages support a small, testable vertical slice; Python is
also convenient for golden fixtures and optional future LLM integrations.
Native grammar packaging and whole-repository indexing performance are known
trade-offs. Parser and binding versions will be pinned, and the indexing phase
will establish performance budgets before optimization.

TypeScript was considered for JavaScript-first support and pi integration;
Go and Rust were considered for deployment and performance. Those benefits do
not outweigh Python's iteration and integration advantages for the initial
roadmap.

## Roadmap

1. ~~Freeze the CLI and JSON contract and build a fixture/golden corpus.~~ (in
   progress: normative contract frozen, corpus under `tests/fixtures/` and
   `tests/golden/`)
2. Deliver the deterministic Python vertical slice.
3. Add scope-, import-, and class-aware semantic resolution.
4. Generalize through JavaScript and TypeScript language adapters.
5. Add indexing, external caching, real-repository validation, and a
   compatibility wrapper.
6. Add optional LLM assistance as a separate, non-authoritative layer.

The repository is currently at the bootstrap stage; implementation is tracked
through the GitHub issues.

## Contract and validation

The normative V1 CLI/JSON contract is
[design/cli-json-contract.md](design/cli-json-contract.md). Every fixture
result, diagnostic, and exit status in `tests/golden/` is derivable from that
contract and its corpus alone, without running a resolver. The corpus is
validated by contract-only validators under `tests/` (run with
`python3 -m pytest`); expectations are never generated from resolver output.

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
