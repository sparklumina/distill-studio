# providers

Copy one fragment below into the `models.providers` list in `distill.yaml` and
point the `${…}` variables at your own endpoint. These files are configuration
fragments, not standalone `distill.yaml` documents.

Every file names environment variables instead of embedding values:

- `*_BASE_URL` — the OpenAI-compatible base URL (no trailing path is required);
- `*_API_KEY` — read only by the HTTP client, never written to disk;
- `*_MODEL` — the model identifier the endpoint expects.

See `docs/CLOUD.md` for role resolution, retry and error semantics, and for the
`synthesize`, LLM judge and `eval.target: openai_proxy` workflows.

| File | Typical role |
| ---- | ------------ |
| `openai_compatible.yaml` | Any OpenAI-compatible gateway |
| `deepseek.yaml` | A hosted chat model used as teacher or judge |
| `ark.yaml` | A hosted model used as an evaluation target |
| `local.yaml` | A local server, no key required |

Do not commit real endpoints or keys. Use `providers check` to confirm a
fragment is reachable, and `synthesize --dry-run` to estimate spend before a
real synthesis run.
