---
"distill-studio": patch
"create-distill-studio": patch
"@sparklumina/distill-studio": patch
---

Complete the npm publishing metadata and refresh the release documentation. Each
package manifest now carries `repository` (with its own `directory`),
`homepage` and `bugs`, which npm trusted publishing requires, and the web
package defaults to public access on publish. The Python distributions gain
Homepage and Issues links, the package descriptions and module docstrings
describe the shipped behaviour instead of a placeholder, and the README, roadmap
and deployment documents no longer describe the repository as unpublished. The
release guide now documents the verified npm, PyPI and GHCR prerequisites for
the first public release.
