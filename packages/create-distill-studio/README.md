# create-distill-studio

Scaffold a self-contained [Distill Studio](../../README.md) project from a bundled
template. The package is offline and dependency-free: it copies files, rewrites two
configuration lines, and optionally runs `git init`. It never installs packages and
never contacts the network.

```sh
# from the v0.1.3 release assets (npm tarballs and Python wheels in ./dist):
npx ./dist/create-distill-studio-0.1.3.tgz my-project --template structured-extract
# once published on npm, the registry equivalents are:
#   npm create distill-studio@latest my-project
#   npx create-distill-studio my-project --template structured-extract
```

The generated project needs the Python engine and the Node CLI, installed separately
from the same release assets (installation fetches the declared dependencies once;
after that the project runs offline):

```sh
python3 -m pip install ./dist/distill_studio_pipeline-0.1.3-py3-none-any.whl ./dist/distill_studio_server-0.1.3-py3-none-any.whl
npm install -g --prefix "$HOME/.local" ./dist/distill-studio-0.1.3.tgz ./dist/sparklumina-distill-studio-0.1.3.tgz
export PATH="$HOME/.local/bin:$PATH"   # no sudo; plain `npm install -g` works if your global dir is user-writable
# once published on PyPI and npm:
#   python3 -m pip install distill-studio-server distill-studio-pipeline
#   npm install -g distill-studio @sparklumina/distill-studio
cd my-project
distill-studio validate
distill-studio data freeze --name toy-nlu-v1 --source template:toy-nlu
distill-studio run --json
```

## Templates

| id                  | Shape                                              | Default preset |
| ------------------- | -------------------------------------------------- | -------------- |
| `toy-nlu` (default) | Intent + slot extraction over short utterances     | `qwen3.5-0.8b` |
| `structured-extract`| Six-field document extraction                      | `qwen3.5-0.8b` |
| `chat-assistant`    | Multi-turn replies, tool calls and transcripts     | `qwen3.5-2b`   |
| `minimal`           | A single config file plus a starter domain pack     | `qwen3.5-0.8b` |

Every template includes `distill.yaml`, a `domain/` pack (seeds, heldout gold,
judge, render templates), a `README.md`, and an ignore file. The full set is
also available in the repository's `templates/` directory.

## Options

```
create-distill-studio <dir> [options]

  --template <id>   template id (default: toy-nlu)
  --preset <id>     override training.preset in the generated distill.yaml
  --no-install      accepted for compatibility; no install is ever run
  --no-git          skip `git init`
  --dry-run         print the files that would be written, write nothing
  --json            print exactly one JSON object on stdout
  -h, --help        print help and exit 0
```

The target directory must be new or empty; existing files and symbolic links are
never replaced. Scaffolding into a non-empty directory exits 2 without writing.
The generated project name is the target directory's basename. Pass `--preset`
to change the preset recorded in `distill.yaml`; the preset id is written, never
downloaded.

## JSON output

`--json` writes one object and nothing else:

```json
{
  "ok": true,
  "template": "toy-nlu",
  "target": "/path/to/my-project",
  "project": "my-project",
  "preset": "qwen3.5-0.8b",
  "dry_run": false,
  "files": ["/path/to/my-project/README.md"],
  "next": ["..."],
  "git": { "initialized": true, "skipped": false }
}
```

On failure the object is `{ "ok": false, "exit_code": 2, "error": { "code",
"message", "hint" } }`. Exit codes: `0` success, `1` filesystem or template
failure, `2` usage, target or option error.

## Offline guarantees

- No runtime dependencies; the package does not read a lockfile or registry.
- No `npm install`, `pip install`, model download or HTTP request is performed.
- The only child process is `git init`, skipped with `--no-git` and ignored on
  failure.
- Templates are bundled byte-identically from the repository's `templates/`
  directory. The repository test suite compares them so the copies cannot drift.
- The template's ignore file ships as a `gitignore` resource (npm excludes
  dotfiles) and is written to `.gitignore` in the generated project.

## Layout

```
bin/create-distill-studio.js   executable entry
src/cli.js                     argument parsing, copying, config rewrites
templates/<id>/                bundled copies of the four project templates
test/                          node:test suite, including template parity
```

## Development

```sh
npm test        # node --test test/*.test.js
```

Version `0.1.3`. The package is ESM, requires Node 18 or newer and has no
dependencies.
