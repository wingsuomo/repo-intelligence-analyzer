<div align="center">
  <h1>Repo Intelligence</h1>
  <p><strong>Understand any codebase. Verify every claim in source.</strong></p>
  <p>Your local, evidence-first codebase intelligence workbench.<br>Pin a commit, explore semantic architecture and call flows, read generated Wiki chapters, and trace every citation back to exact lines and SHA-256 hashes.</p>
  <p><strong>Local-first · Python 3.12+ &amp; Node.js 22+ · FastAPI + Next.js · MIT License · No telemetry</strong></p>
  <p><strong>English</strong> · <a href="README.zh-CN.md">简体中文</a></p>
  <p>
    <a href="#why-repo-intelligence">Why Repo Intelligence</a> ·
    <a href="#quick-start">Quick start</a> ·
    <a href="#model-configuration">Model configuration</a> ·
    <a href="#architecture--layout">Architecture</a> ·
    <a href="#local-first-explicit-boundaries">Boundaries &amp; security</a>
  </p>
</div>

## Why Repo Intelligence

Codebases are easiest to trust when high-level explanations stay tethered to committed source. Repo Intelligence combines deterministic multi-language parsing with grounded LLM generation inside a local workbench.

| Your question | What Repo Intelligence brings into view |
| --- | --- |
| **“How is this repository structured?”** | Semantic architecture map grouping real file members into responsibility components, with aggregated code edges and coverage boundaries. |
| **“How does execution flow from this function?”** | Cross-file call-flow tracing from any entry function, scoped to components if needed, with depth/node budgets and explicit unresolved or truncated calls. |
| **“Can I trust what the Wiki or Q&amp;A says?”** | Every citation is verified against pinned-commit file paths, line ranges, and SHA-256 content hashes; model explanations stay clearly marked as inferred. |
| **“Where is feature X implemented?”** | Hybrid retrieval combining FAISS vector search, BM25 lexical matching, and dependency-graph expansion with cached local embeddings. |
| **“What actually changed between commits?”** | Incremental rebuilds that reuse unchanged parses and embeddings, plus a Diff view separating Git code changes from parser or index upgrades. |
| **“Can I pause, resume, or export results?”** | Durable SQLite job checkpoints (cancel, retry, single-instance resume) and one-click ZIP knowledge-pack export containing docs, graphs, semantic model, evidence, and source. |

## Quick start

**Prerequisites:** Node.js 22+, Python 3.12+, and Git.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
npm ci
cp .env.example .env
npm run dev
```

You can also launch with `./dev`. Once running, open:

- **Workbench:** `http://127.0.0.1:3007`
- **API docs:** `http://127.0.0.1:8007/docs`

Press `Ctrl+C` to stop both services. Both entrypoints automatically compile the bundled parser core on startup.

### Importing a repository

Click **Import Repository** in the workbench to analyze either:

- **Local Git repositories:** Enter a path or use the macOS native folder picker to browse any readable Git repository on your machine (including `.git`-file worktrees). Directory access is unrestricted unless `REPO_ALLOWED_ROOT` is explicitly set.
- **Public remote repositories:** Paste a public HTTPS URL from GitHub, GitLab, or Bitbucket.

## Model configuration

Repo Intelligence reads only the project `.env` (or `REPO_ENV_FILE`) and process environment variables (environment variables take precedence). Configuration, model weights, and SQLite/FAISS data are excluded from Git.

### Codex CLI + local FastEmbed (default example)

```dotenv
REPO_LLM_PROVIDER=codex-cli
REPO_LLM_MODEL=codex:your-model
REPO_EMBEDDING_PROVIDER=fastembed
REPO_EMBEDDING_MODEL=intfloat/multilingual-e5-small
```

- **Codex CLI:** Reuses your existing local CLI login inside an empty temporary directory with native shell, app, browser, and plugin tools disabled; source reads go exclusively through the workbench's budgeted read-only tools.
- **Per-question & per-analysis model selection:** Choose models separately in the Q&A bar and when starting or retrying an analysis job. Candidate models come from the default model, a comma-separated `REPO_LLM_MODELS` list, or visible entries in your local `CODEX_HOME` (default `~/.codex`). The chosen analysis model persists with the job across retries and restarts.
- **FastEmbed:** Runs `intfloat/multilingual-e5-small` locally on CPU (first run downloads ~465 MB of official ONNX and tokenizer files into `var/models`). Embedding never sends source code to an external service.

### OpenAI-compatible HTTP

Generation and embedding endpoints can be configured independently:

```dotenv
REPO_LLM_PROVIDER=openai
REPO_LLM_BASE_URL=https://your-provider.example/v1
REPO_LLM_MODEL=your-chat-model
REPO_LLM_API_KEY=configure-locally
REPO_EMBEDDING_PROVIDER=openai
REPO_EMBEDDING_BASE_URL=https://your-provider.example/v1
REPO_EMBEDDING_MODEL=your-embedding-model
REPO_EMBEDDING_API_KEY=configure-locally
```

Requests target `/chat/completions` and `/embeddings`. When no generation provider is configured, the workbench falls back to an explicitly labeled structural mode rather than presenting templates as model output. Switching embedding models requires generating a new snapshot so new vectors are not mixed with an old index.

By default, Wiki catalogs are capped at **6 chapters** (`REPO_MAX_CHAPTERS`), Q&A/document tool budgets default to **3 rounds** (`REPO_MAX_TOOL_ROUNDS`; the architecture stage allows at least 5 rounds and 24 read-only calls), and single model calls time out at **240 seconds** (`REPO_MODEL_TIMEOUT`).

## Architecture & layout

Pipeline: **Pinned Commit → Multi-language AST & Fingerprints → Hybrid Retrieval Index → Semantic Architecture, Wiki & Flows → Citation Verification → Immutable Snapshot**.

```text
apps/api/                 FastAPI endpoints, job scheduler, SQLite store, snapshot publisher
apps/web/                 Next.js, React Flow, and TanStack Query workbench UI
services/analyzer-ts/     Node/Tree-sitter multi-language parser and TypeScript fallback
services/analyzer_py/     Python scope, import, and call-relation resolver
services/intelligence/    LLM providers, line-tracked chunking, hybrid retrieval, evidence, workflows
vendor/                   Bundled parser core and third-party open-source licenses
packages/schemas/         OpenAPI schema and generated TypeScript types
tests/                    Contract, recovery, incremental, i18n, and navigation test suites
scripts/                  Local dev runner, schema exporter, and standalone model verification
docs/                     UI and architecture design notes
```

### Environment variables

| Variable | Default | Purpose |
| --- | --- | --- |
| `REPO_ALLOWED_ROOT` | Unrestricted | Optional root directory constraint for local repository imports |
| `REPO_DATA_DIR` | `var` | Directory for SQLite (`knowledge.sqlite3`), FAISS indexes, and model cache |
| `REPO_NODE` | Set by startup script | Path to the Node.js binary used by the parser subprocess |
| `REPO_ENV_FILE` | Project `.env` | Custom path to an environment configuration file |

<details>
  <summary><strong>Development &amp; verification commands</strong></summary>

```sh
npm test
npm run test:navigation
npm run test:locale
npm run build
npm run typecheck
npm run schema
./node_modules/.bin/openapi-typescript packages/schemas/openapi.json -o apps/web/src/lib/schema.d.ts
```

To run end-to-end verification against a real configured model using the built-in standalone fixture:

```sh
.venv/bin/python scripts/verify_models.py
```

</details>

## Local-first. Explicit boundaries.

- **Local single-user workbench:** Repo Intelligence runs as a single local instance bound to `127.0.0.1`. It does not include multi-user authentication, private repository credential management, or isolated execution workers. **Do not expose this service directly to the public internet through a reverse proxy without authentication.** Set `REPO_ALLOWED_ROOT` if you want to restrict browsable local paths.
- **Read-only & static guarantees:** Analysis reads committed Git blobs only, never executes scripts inside target repositories, and ignores uncommitted working-tree changes. Verified citations prove exact file location and SHA-256 hash in the pinned commit—not runtime execution proof.
- **Scan & language limits:** Scans up to 10,000 text files and 512 KB per file, skipping dependencies, build artifacts, environment files, and lockfiles with explicit per-file skip reasons. Python, TypeScript/JavaScript, C#, Go, Rust, and Java have dedicated grammar regression suites (TS/TSX syntax gaps or embedded NULs are handled by a strict TypeScript compiler fallback); other languages rely on underlying grammar support.
- **Out of current scope:** Concept Map, runtime execution traces, full multi-turn conversations, and semantic architecture diffs are left for future iterations. See [docs/DESIGN.md](docs/DESIGN.md) for UI and design details.

## License & acknowledgements

Released under the **MIT License** — see [LICENSE](LICENSE). Third-party open-source attributions and licenses are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
