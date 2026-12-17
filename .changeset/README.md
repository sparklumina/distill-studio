# Changesets

This directory holds [changesets](https://github.com/changesets/changesets) for
the npm packages in this repository.

To add one, run:

```sh
npx changeset
```

Pick the packages you changed and the bump type (`patch`, `minor`, `major`),
then write a short, user-facing summary. Commit the generated Markdown file with
the rest of your change.

## Release flow

1. Changesets accumulate on `main` as features merge.
2. In the release pull request, run `npx changeset version`. It bumps the npm
   package versions and writes each package's `CHANGELOG.md`.
3. Then align every non-npm version literal with the new number:

   ```sh
   node scripts/release/sync-versions.mjs sync --from-changesets
   node scripts/release/sync-versions.mjs check --expect <x.y.z>
   ```

   The sync script owns the Python distributions (`pyproject.toml` and
   `__version__`), the CLI `VERSION` constant and an optional root `VERSION`
   file. They are no longer bumped by hand.
4. Commit the version bump and the synced literals together, merge, then push a
   `v<x.y.z>` tag. The tag starts `release.yml`, which verifies the tag against
   every release unit and publishes the GitHub Release with the npm tarballs and
   Python wheels attached.
5. The registry workflows (`publish-npm.yml`, `publish-pypi.yml`,
   `docker-publish.yml`) are manual and only upload when the repository is
   public and `publish: true` is passed. See `docs/RELEASE.md`.

Rehearse the whole flow locally without touching the working tree or any
registry:

```sh
bash scripts/release-rehearsal.sh
```

`npx changeset status` lists the pending changesets. `.changeset/config.json`
keeps `access: "restricted"` until the repository is public; switch it to
`"public"` as part of the public-release checklist, not before.
