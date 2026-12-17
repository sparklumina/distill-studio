# Contributing to Distill Studio

Thanks for helping. This document covers local setup, the checks we expect, and
the review workflow. If you are an AI agent, read `AGENTS.md` as well — it is the
same rules in agent-facing form.

## Prerequisites

- Node.js >= 18 and npm (CI uses Node 22; development uses the current LTS).
- Python >= 3.10 and a virtual environment tool (`python3 -m venv`).
- `git`, plus optionally `gitleaks` and `actionlint` for the hygiene checks.

## Install

```sh
git clone https://github.com/sparklumina/distill-studio.git
cd distill-studio
npm install
```

`npm install` installs the workspace dependencies for `packages/web` and
`packages/cli` from the committed `package-lock.json`.

For the Python packages:

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e ./packages/server -e ./packages/pipeline pytest ruff
```

## Everyday commands

| Goal              | Command                                                       |
| ----------------- | ------------------------------------------------------------- |
| Lint (JS/TS)      | `npm run lint`                                                |
| Typecheck         | `npm run typecheck`                                           |
| Unit tests        | `npm test`                                                    |
| App build         | `npm run build`                                               |
| Embed build       | `npm run build:lib`                                           |
| CLI smoke test    | `npx --no-install distill-studio --version`                   |
| Python lint       | `ruff check packages/server packages/pipeline`                |
| Python tests      | `pytest packages/server packages/pipeline`                    |
| Desensitization   | `bash scripts/desensitize-scan.sh`                            |
| Scanner self-test | `bash scripts/desensitize-scan.sh --self-test`                |
| Secret scan       | `gitleaks dir --config .gitleaks.toml --no-banner --redact .` |
| Workflow lint     | `actionlint .github/workflows/ci.yml`                         |

Run all of them before opening a pull request. CI runs the same set on Linux.

## Repository hygiene

### Desensitization scan

`scripts/desensitize-scan.sh` scans every tracked and untracked-but-not-ignored
file plus the commit messages of the current branch. It must report 0 hits and
exit 0. The pattern list is stored base64-encoded inside the script on purpose:
the plaintext terms must never appear in this repository, so never inline a
pattern, and never add a whitelist, exemption or narrowing to the script. If the
scan reports a hit, rewrite the text — do not silence the check.

`bash scripts/desensitize-scan.sh --self-test` proves the scanner still works: it
derives a sample term at runtime, injects it into a temporary directory, and
requires a non-zero exit with a `file:line:match` report, then requires a clean
temporary file to exit 0.

### Secret scanning

`.gitleaks.toml` extends the stock gitleaks rules. Both commands must be clean:

```sh
gitleaks dir --config .gitleaks.toml --no-banner --redact .
gitleaks git --config .gitleaks.toml --no-banner --redact .
```

Never commit credentials. Configuration references environment variables by name
only; use placeholders such as `${OPENAI_API_KEY}` in documentation and fixtures.

## Branches and commits

- Branch from `main`: `dev/<short-slug>` (or `feat/<short-slug>`); one task per
  branch. The slug is a purely semantic short name describing the change and
  must not contain an internal tracker id (a letter-dash-digits shape such as
  the private tracker uses). Pull request titles and bodies, and commit
  messages, follow the same rule.
- Use conventional-ish subjects (`feat:`, `fix:`, `docs:`, `test:`, `chore:`),
  imperative, 72 characters or fewer, with the why in the body.
- Never push to `main` directly — open a pull request and wait for CI.
- Do not force-push a branch that is under review.

## Changesets

We use [changesets](https://github.com/changesets/changesets) for npm package
versions and release notes. For any user-visible change:

```sh
npx changeset
```

Commit the generated file in `.changeset/`. Do not edit package versions by hand;
the release pull request runs `changeset version`.

## Clean-clone verification

Before asking for review, confirm a fresh clone works from scratch:

```sh
rm -rf /tmp/distill-clean && git clone --branch <your-branch> . /tmp/distill-clean
cd /tmp/distill-clean
npm install
npm run build
npx --no-install distill-studio --version
npm run lint
npm run typecheck
npm test

python3 -m venv /tmp/distill-venv
. /tmp/distill-venv/bin/activate
pip install -e ./packages/server -e ./packages/pipeline pytest ruff
python -c "import distill_studio_server as s; print(s.__version__)"
python -c "import distill_studio_pipeline as p; print(p.__version__)"
ruff check packages/server packages/pipeline
pytest packages/server packages/pipeline
```

Everything must exit 0. Remove the temporary clone and virtual environment
afterwards (`deactivate`, then `rm -rf /tmp/distill-clean /tmp/distill-venv`).

## Pull requests

- Keep the description short: what changed, why, how you verified it.
- Link the roadmap task id it implements (for example `R-01`).
- CI must be green: `node`, `python`, `desensitize-scan`, `gitleaks`.
- Reviewers check both the standards (style, tests) and the spec (`docs/PRD.md`).

## License

By contributing you agree that your contribution is licensed under the MIT
license (see `LICENSE`).
