# Release guide

Distill Studio releases the npm packages, the Python distributions and the
optional container image from one version number. This document describes the
local rehearsal, the version flow, the guarded publish workflows and the
remaining maintainer steps for publishing to the registries.

The repository is public; the publish workflows still upload only when started
with `publish: true`. No release step in this repository publishes anything on
its own.

## Version discipline

- The repository stays on `0.x` during the first release cycle: a release is a
  **minor** bump (`0.2.0`, `0.3.0`, ...) and a fix-only release is a patch on
  that line. There is no `1.0.0` until a 1.0 acceptance pass says so.
- One tag is one complete release. Every publishable package carries the same
  version; do not tag a partial release and do not publish a single package on
  its own.
- A version is only written by tooling:
  - `changeset version` bumps the npm packages and updates their changelogs.
  - `scripts/release/sync-versions.mjs` aligns the Python `pyproject.toml`
    files, the Python `__version__` constants and the CLI `VERSION` constant
    with the npm version.
  - Never edit a version literal by hand except while resolving a conflict.
  - The one-line installer's `VERSION` constant in `scripts/install.sh` is not a
    discovered release unit: bump it together with the release (`VERSION="0.1.3"`),
    and update the README one-line install command, badges and asset names in both
    languages (`README.md`, `docs/zh/README.md`).

### Version sync

```sh
node scripts/release/sync-versions.mjs check                 # exits 1 on drift
node scripts/release/sync-versions.mjs check --expect 0.1.3  # also compares the tag
node scripts/release/sync-versions.mjs sync --from-changesets
node scripts/release/sync-versions.mjs sync --version 0.1.3  # explicit override
```

Discovery is dynamic: every non-private npm workspace, every
`packages/*/pyproject.toml`, every Python `__init__.py` that declares
`__version__`, the CLI `src/version.js` constant and an optional root `VERSION`
file are checked. A package that does not exist yet is skipped rather than
assumed. `--json` prints one object with `ok`, `version`, `units` and `changed`.

## Release flow

1. **Collect changesets.** Every user-visible change merges with a changeset
   (`npx changeset`). See `.changeset/README.md`.
2. **Rehearse locally.** Run the rehearsal against an unmodified copy of the
   tree:

   ```sh
   bash scripts/release-rehearsal.sh --out /tmp/rehearsal
   ```

   It runs `changeset version`, syncs the Python side, checks the version,
   packs every publishable npm package, builds one wheel per Python
   distribution, installs those wheels into a fresh virtual environment,
   unpacks the CLI tarball and runs the toy demo end to end. It never touches
   the working tree and never publishes. The result is `PASS` or `FAIL` in
   `rehearsal-report.json` (steps, artifacts, sha256) and
   `rehearsal-summary.md`. Docker is skipped when the daemon is unreachable or
   `docker/Dockerfile` is absent; `--skip-docker` forces the skip.

3. **Open the version pull request.** On the release branch run:

   ```sh
   npx changeset version
   node scripts/release/sync-versions.mjs sync --from-changesets --json
   node scripts/release/sync-versions.mjs check --expect <x.y.z>
   ```

   Commit the version bump, the generated changelogs and the synced Python
   versions together. CI must be green before merge.

4. **Tag after merge.** Tag the merge commit on `main` and push the tag:

   ```sh
   git tag -a v<x.y.z> -m "v<x.y.z>"
   git push origin v<x.y.z>
   ```

   `release.yml` verifies that the tag matches every release unit, builds the
   npm tarballs and wheels, writes the release notes from `CHANGELOG.md` and
   attaches the artifacts to the GitHub Release.

5. **Publish.** A maintainer starts `publish-npm.yml`, `publish-pypi.yml` or
   `docker-publish.yml` with `publish: true`. Each workflow refuses to upload
   while the repository is private and falls back to building and packing only.

## What the workflows guard

All three publish workflows share the same gate:

```
repository visibility == public  &&  workflow input publish == true
```

Otherwise they run their offline half and exit successfully with a notice.
`release.yml` only creates GitHub Release objects and attaches build artifacts;
it never calls a package registry. Without a tag push nothing runs.

| Workflow             | Trigger                          | Real action when allowed                                |
| -------------------- | -------------------------------- | ------------------------------------------------------- |
| `release.yml`        | tag `v*` or manual `tag` input   | create/update the GitHub Release and attach artifacts   |
| `publish-npm.yml`    | manual (`publish`, `tag` inputs) | `npm publish --provenance` per workspace package        |
| `publish-pypi.yml`   | manual (`publish`, `tag` inputs) | `pypa/gh-action-pypi-publish` in the `pypi` environment |
| `docker-publish.yml` | manual (`publish`, `tag` inputs) | push `ghcr.io/<owner>/distill-studio:<version>`         |

The container workflow only tags the exact version for `0.x`; a
`<major>.<minor>` tag and `latest` are added from `1.0.0` on. It reports the
absence of `docker/Dockerfile` as a notice and succeeds, so a base branch
without the container package is not red.

## Public release setup (remaining maintainer steps)

The repository is public, the clean-history snapshot is published and the
GitHub Release v0.1.3 carries the five offline install packages (three npm
tarballs and two Python wheels). The GHCR image is published too
(`ghcr.io/sparklumina/distill-studio:0.1.3`;
`linux/amd64`; 0.x publishes the exact version tag only). The npm registry and
PyPI are not published yet. Everything below is account and organisation setup
performed by a maintainer; no credential or account detail is stored in this
repository. The facts were checked against the npm, PyPI and GitHub
documentation in December 2026.

1. **Repository visibility.** The repository is public. Workflows read
   `github.event.repository.visibility` at run time, so a private fork or a
   reverted visibility stays in dry-run mode.

2. **npm account, scope and trusted publishing.**

   - An npm user named `sparklumina` with 2FA enabled is enough. The
     `@sparklumina` scope does **not** need an npm organisation: a user scope is
     publishable by the same account (a same-named organisation also works).
   - For each package (`distill-studio`, `create-distill-studio`,
     `@sparklumina/distill-studio`) open the package settings on npmjs.com →
     Trusted publishing and add a GitHub Actions publisher with Organization or
     user `sparklumina`, Repository `distill-studio`, Workflow filename
     `publish-npm.yml` (the bare file name with its `.yml` extension; the file
     lives in `.github/workflows/`), Environment left empty, and **Allowed
     actions must include `npm publish`**. Configurations created after
     2026-09-03 default to `npm stage publish` only, so the checkbox has to be
     changed explicitly.
   - A newly saved configuration must complete its first successful publish
     within **2 days**; afterwards it expires and has to be deleted and created
     again. The first successful publish binds the configuration to the
     repository.
   - **Bootstrapping a new package name.** npm's trusted-publishing token
     exchange requires the package to exist already (npm/documentation#1926): a
     first OIDC publish of a brand-new name fails, and npm has no pending
     publisher like PyPI. Two reliable options:
     - a maintainer publishes the first version by hand once
       (`npm login`, then `npm publish --access public --workspace <name>` from
       the repository root); later releases can use the workflow's OIDC publish;
     - or, once the package exists, configure it from a terminal with
       `npm trust github <pkg> --file publish-npm.yml --repo sparklumina/distill-studio --allow-publish`
       (npm ≥ 11.15.0 and a 2FA prompt). Whichever path is used,
       `repository.url` in the package manifest must match the GitHub repository
       exactly, which the manifests in `packages/` now do.
     - Alternative that would need a workflow change (not enabled today):
       `npm stage publish` can create a `0.0.0-stage` placeholder for a new
       name, which takes effect after a maintainer approves it with 2FA.
   - No long-lived npm token is stored and `NODE_AUTH_TOKEN` stays unset.
     Provenance is generated by trusted publishing, which requires a public
     repository.

3. **PyPI trusted publisher and environment.** The `pypi` GitHub environment
   already exists (add required reviewers if wanted). On PyPI, add a **pending**
   trusted publisher for each project — `distill-studio-server` and
   `distill-studio-pipeline` — with owner `sparklumina`, repository
   `distill-studio`, workflow `publish-pypi.yml` and environment `pypi`. The
   first successful publish creates the project and turns the pending publisher
   into a normal one. A pending publisher does not reserve the name: anyone can
   claim it until the first real upload.

4. **GHCR permissions (done).** The image is published:
   `ghcr.io/sparklumina/distill-studio:0.1.3` is public. The workflow already
   has `packages: write`; a maintainer confirms that Actions may create packages
   under the account. The package created by the first push is **private** by
   default — linking it to the repository inherits permissions, not
   visibility — so after that push set the package visibility to public in its
   settings. Changing a package from private to public is irreversible.

5. **Docker daemon (local rehearsal only).** The container step of the rehearsal
   needs a running daemon and `docker/Dockerfile`; without them it is reported
   as skipped.

6. **Release checklist.** Before any registry is contacted: the desensitization
   scan reports zero hits, the clean-history snapshot is a single commit with a
   neutral author, the release checklist items are re-verified on a clean
   machine, and the licence is checked. For every version bump, also sync
   `scripts/install.sh` (`VERSION` constant and the `--version` default in its
   usage text) and the README one-line install command, and run
   `sh scripts/install.sh --help` to confirm the printed default matches.

7. **Agent skill sync.** Once the packages are published on npm and PyPI,
   publish the skill through the release channels and point the harness install
   templates at the public npm and PyPI names.

## Rollback and failure handling

- **A bad tag was pushed.** Do not move or delete the tag once a workflow has
  run. Add a changeset with the fix, bump the patch, tag the new version and
  deprecate the broken npm version (`npm deprecate <name>@<version> "<message>"`)
  if it reached the registry. Never force-push a release branch.
- **A release unit is at the wrong version.** Fix it with
  `sync-versions.mjs sync --version <x.y.z>`, commit, and re-tag only if the tag
  has not been used by a publish workflow.
- **A publish workflow fails at the registry.** The dry run and the build
  artifacts remain attached to the run. Re-run the workflow after fixing the
  cause; npm and PyPI reject an already-published version, so a retry needs a new
  version.

## Troubleshooting

| Symptom                               | Cause and fix                                                                                                                                                                                                                                                                                                                                                                                                             |
| ------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `npm ERR! code ENEEDAUTH`             | The run was not on a public repository or trusted publishing is not configured; check the guard notice and the npm Trusted Publisher settings. A brand-new package name needs its first version to exist before OIDC works — publish it by hand once or configure it with `npm trust github ... --allow-publish` — and a trusted-publishing configuration that does not complete its first publish within 2 days expires. |
| `OIDC` / `id-token` permission error  | The job must keep `permissions: id-token: write`; verify the environment name matches the PyPI configuration.                                                                                                                                                                                                                                                                                                             |
| `docker info` hangs in the rehearsal  | The daemon is not running; the step is reported as skipped. Start Docker or pass `--skip-docker`.                                                                                                                                                                                                                                                                                                                         |
| Rehearsal fails at `wheels`           | `invalid command 'bdist_wheel'` or a setuptools error means the default `python3` has an old setuptools or no `build`/`wheel`; a plain venv does not include them either. Install `build`, `wheel` and `setuptools>=68` into that interpreter, or create a venv with them and pass `--venv <venv>/bin/python` or set `DISTILL_RELEASE_PYTHON`. The report's `notes` list the build modes attempted.                       |
| Rehearsal fails at `venv-install`     | The wheel import did not match the release version or resolved to the source tree; inspect `logs/import-probe.log` and `logs/venv.log`.                                                                                                                                                                                                                                                                                   |
| `sync-versions check` exits 1         | Print the JSON report to see which unit drifted, then run `sync --version <x.y.z>`.                                                                                                                                                                                                                                                                                                                                       |
| Changesets exits with "no changesets" | Nothing to version; the release branch has no pending changesets. Add one or skip the version PR.                                                                                                                                                                                                                                                                                                                         |

## Local script reference

| Script                                  | Purpose                                                             |
| --------------------------------------- | ------------------------------------------------------------------- |
| `scripts/release/lib.mjs`               | Release-unit discovery and version literal read/write helpers       |
| `scripts/release/sync-versions.mjs`     | `check`, `sync --version`, `sync --from-changesets`, `list`         |
| `scripts/release/changelog-section.mjs` | Extract one version's section from `CHANGELOG.md` for release notes |
| `scripts/release-rehearsal.sh`          | Offline release rehearsal (AC-12)                                   |
| `npm run release:check`                 | Shortcut for `sync-versions.mjs check`                              |
| `npm run release:rehearse`              | Shortcut for `release-rehearsal.sh`                                 |
