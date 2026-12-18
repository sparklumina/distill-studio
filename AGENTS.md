# AGENTS.md — guidance for coding agents

This file is the contract for agents (Codex, Claude, or any harness that can run
a command) working in this repository. Humans should read `CONTRIBUTING.md`;
the product intent lives in `docs/PRD.md` and the task breakdown in
`docs/ROADMAP.md`.

## What this repository is

Distill Studio is a local-first, agent-native distillation workbench: pick a
small base model, bring your own data, optionally use a teacher endpoint to grow
and label it, train on your own hardware (or a mock adapter), evaluate against
gates, and serve the result behind an OpenAI-compatible gateway.

The repository is the v0.1 implementation: the pipeline, CLI, Studio API,
inference gateway, agent interfaces and project templates work end to end
against the version-1 configuration contract. v0.1.3 is released on GitHub
Releases, the repository is public, and the container image is published on
GHCR; the npm, PyPI and GHCR publish workflows upload only while the repository
is public and `publish: true` is passed. Do
not push to `main`
directly — open a pull request and wait for CI.
Keep placeholders honest: a convention documented as **reserved** has no loader
yet, so never document or rely on it as if it worked.

## Directory map

| Path                             | Purpose                                                                                                  |
| -------------------------------- | -------------------------------------------------------------------------------------------------------- |
| `packages/web`                   | npm `@sparklumina/distill-studio` — React 19 + Vite 6 + TS app and embed                                 |
| `packages/cli`                   | npm `distill-studio` — ESM CLI; bundles templates, skills, harnesses, default scripts and the MCP schema |
| `packages/create-distill-studio` | npm `create-distill-studio` — offline scaffolder with bundled templates                                  |
| `packages/server`                | Python `distill-studio-server` (src layout, floor 3.10)                                                  |
| `packages/pipeline`              | Python `distill-studio-pipeline` (src layout, floor 3.10)                                                |
| `examples/toy-nlu`               | Example domain pack used by the toy template and tests                                                   |
| `templates/`                     | Project templates; source of truth for the byte mirrors in both npm packages                             |
| `presets/`                       | Model presets, recipes, exported JSON Schema and the seven default scripts                               |
| `providers/`                     | Example cloud provider configs (placeholders, no credentials)                                            |
| `mcp/`                           | MCP user docs and the canonical `tools.json` tool schema                                                 |
| `harnesses/`                     | Per-harness install templates                                                                            |
| `skills/distill-studio/`         | The agent skill source; mirrored into the CLI package                                                    |
| `scripts/`                       | Scanner, harness verifier, release rehearsal, `release/` version tooling                                 |
| `docs/`                          | User docs, PRD, roadmap, development, release and adapter notes                                          |
| `docker/`                        | Image and compose packaging                                                                              |
| `.github/workflows/`             | CI, desensitization scan, secret scan, npm/PyPI/GHCR publishing                                          |

## Commands

Node (works from the repository root):

```sh
npm install            # installs workspace dependencies
npm run lint           # eslint (flat config)
npm run typecheck      # tsc --noEmit for each package that has it
npm test               # vitest (web) + node:test (cli, create-distill-studio)
npm run build          # static app build -> packages/web/dist
npm run build:lib      # embed library build -> packages/web/dist-lib
npm run release:check  # versions aligned across npm, Python and the image
npm run release:rehearse  # end-to-end rehearsal; Docker step skips if absent
npx --no-install changeset status
npx --no-install distill-studio --version
node packages/cli/bin/distill-studio.js skills install --for all --project --dry-run --json
node packages/cli/bin/distill-studio.js mcp   # JSON-RPC 2.0 on stdio
```

Python:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ./packages/server -e ./packages/pipeline pytest ruff
ruff check packages/server packages/pipeline
pytest packages/server packages/pipeline
```

Repository hygiene:

```sh
bash scripts/desensitize-scan.sh            # must print 0 hits, exit 0
bash scripts/desensitize-scan.sh --self-test
bash scripts/verify-harness.sh all --allow-skip
actionlint .github/workflows/*.yml
gitleaks dir --config .gitleaks.toml --no-banner --redact .
gitleaks git --config .gitleaks.toml --no-banner --redact .
```

## Desensitization rules (non-negotiable)

This repository is public-facing from the start of the release process. The
following categories are forbidden **everywhere**: source, docs, comments,
tests, workflows, changelog, changesets, filenames and commit messages.

1. Network identifiers: private or corporate IP addresses, internal hostnames,
   and vendor domain names (including their subdomains).
2. Internal filesystem paths: mount points and shared-cluster directories from
   a development or training machine.
3. Personal names and account handles of contributors, reviewers or customers.
4. Internal task/issue identifiers: the private tracker uses a letter-dash-number
   shape; the scanner encodes that shape, so never write one by hand. This repo
   uses `R-01`…`R-14` ids in `docs/ROADMAP.md` instead.
5. Business terminology: internal product code names, hardware part numbers and
   domain event constants that came from the source material.
6. Release tags from the pre-public prototype series.
7. Secret shapes: provider API key strings and long bearer tokens.

How to comply:

- Write neutral, generic examples. If you need an identifier, invent an obviously
  synthetic one (`example.com`, `acme`, `user@example.com`).
- Never copy text from the internal source material into this repository; rewrite
  it in generic product language.
- `scripts/desensitize-scan.sh` scans tracked and untracked-but-not-ignored files
  plus the current branch's commit messages. Run it before every commit and keep
  it at 0 hits.
- The pattern list is stored base64-encoded inside the script. Do not add a
  plaintext pattern, a whitelist, an exemption or a "skip" flag to silence a hit —
  rewrite the text instead. Do not add allowlists to `.gitleaks.toml` for repo
  content.
- The self-test derives a sample term at runtime from the decoded list, injects it
  into a temporary directory, and asserts that the scanner fails with a
  `file:line:match` report; it must leave no temporary files behind.
- Never commit credentials. Reference environment variables by name only (for
  example `${OPENAI_API_KEY}` in docs); never paste a real key or token.

## Coding standards

- TypeScript: strict mode, no implicit `any`, explicit return types on exported
  helpers. React components stay generic and data-driven — no domain vocabulary.
- JavaScript CLI: ESM, Node >= 18, no runtime dependencies unless justified.
- Python: floor 3.10, type hints, `from __future__ import annotations`, `ruff`
  clean (`E`, `F`, `I`, `B`, `UP`), `pytest` for tests.
- Keep diffs small and focused. Do not reformat unrelated files. Do not add
  dependencies to fix a problem a few lines can solve.
- Versions are owned by changesets. Add a `.changeset/` entry for a user-visible
  change; `node scripts/release/sync-versions.mjs check` aligns npm, Python and
  the image, and the release pull request performs the bump. Never edit a
  version by hand.
- No telemetry, no network calls at import time, no writes outside the project
  work directory.

## Branch and commit conventions

- Branch from `main` as `dev/<short-slug>` (or `feat/<short-slug>`), one task
  per branch. The slug is a purely semantic short name describing the change;
  it must not contain an internal tracker id (a letter-dash-digits shape such
  as the private tracker uses). Pull request titles and bodies, and commit
  messages, follow the same rule.
- Conventional-ish subjects: `feat:`, `fix:`, `docs:`, `test:`, `chore:` —
  imperative mood, 72 characters or fewer; the body explains the why.
- Never push directly to `main`. Open a pull request and let CI pass first.
- Do not rewrite or force-push shared branches; do not amend commits that were
  already reviewed.
- Add a changeset (`npx changeset`) for any user-visible change to an npm package.
  Version bumps happen in the release pull request, not in feature branches.

## Task-branch workflow

1. `git switch -c dev/<short-slug> origin/main`
2. Read the task, then the relevant part of `docs/PRD.md` and `docs/ROADMAP.md`.
3. Implement the task, and keep docs, tests and bundled mirrors in step with the
   code (a mirror is a byte-identical copy; copy, never hand-edit).
4. Run the full command list above; all must exit 0 and the scanner must report
   0 hits.
5. Commit, push the branch, open a pull request against `main`.

## Documentation map

- `docs/QUICKSTART.md`, `docs/CONCEPTS.md`, `docs/CONFIG.md` — getting started
  and the configuration contract.
- `docs/API.md`, `docs/DEPLOY.md`, `docs/MCP.md`, `docs/HARNESSES.md` — the
  Studio API, deployment, MCP server and harness installers.
- `docs/FAQ.md`, `docs/ADAPTERS.md`, `docs/CLOUD.md` — troubleshooting,
  adapter/script contracts and cloud-model assistance.
- `docs/PRD.md` — product requirements and acceptance criteria. The source of
  truth for behaviour.
- `docs/ROADMAP.md` — task ids (`R-01`…`R-14`), dependencies, milestones.
- `docs/DEVELOPMENT.md`, `docs/RELEASE.md` — layout, conventions, release flow.
- `CONTRIBUTING.md` — contributor workflow, including clean-clone verification.
- `CHANGELOG.md` — release notes; `.changeset/` — pending changes.
