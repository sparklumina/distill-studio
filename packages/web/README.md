# @sparklumina/distill-studio (web)

The Distill Studio workbench UI: a React 19 + Vite 6 single-page application
that talks to the local Studio API, plus an embeddable library build of the same
UI for host pages.

Both the app and the embed are data-driven: pages read everything they show from
the Studio API and render whatever the server reports. The front end never
derives gate verdicts, metric deltas or run status on its own, and shows
`未测` for values the server did not measure.

## Scripts

| Command             | What it does                                  |
| ------------------- | --------------------------------------------- |
| `npm run dev`       | Vite dev server on http://localhost:5173      |
| `npm run build`     | Static app build into `dist/`                 |
| `npm run build:lib` | Library (embed) build into `dist-lib/`        |
| `npm test`          | Vitest unit tests (jsdom)                     |
| `npm run typecheck` | `tsc --noEmit` (strict)                       |

From the repository root, `npm run build`, `npm run build:lib` and `npm test`
fan out to this workspace.

## Pages

| Route         | Page                                                        |
| ------------- | ----------------------------------------------------------- |
| `/`           | Overview: project state, next action, recent runs/versions  |
| `/wizard`     | Seven-step setup wizard (`?step=1..7`)                       |
| `/data`       | Data versions, validation and freeze                        |
| `/train`      | Run creation and live stage progress                        |
| `/eval`       | Gate results and metric comparison                          |
| `/reports`    | Run reports and conclusions                                 |
| `/models`     | Model lines and inference gateway status                    |
| `/playground` | Prompt playground against a model line                      |
| `/ops`        | Config editor, doctor and gateway administration            |
| `*`           | Not-found page                                              |

## Runtime configuration

The app reads `window.__DISTILL_CONFIG__` at boot:

```js
window.__DISTILL_CONFIG__ = {
  apiBase: 'http://127.0.0.1:8427', // Studio API origin
  embed: false,
};
```

Never put credentials there: the bootstrap config is part of the served page.
The Playground's inference key lives in memory and, only when the user asks to
remember it for the session, in `sessionStorage['ds_pg_api_key']`. It is never
written to `localStorage`, the URL or logs, and the admin key is never sent to
the browser at all.

## Embedding

```js
import { mount } from '@sparklumina/distill-studio/embed';

const handle = mount(document.getElementById('studio'), {
  baseUrl: 'http://127.0.0.1:8427',
  token: 'optional-bearer-token', // memory only
  initialPath: '/eval', // must start with a single "/"
  theme: { accent: '#8a5a3b', radius: '10px' },
});

handle.unmount();
```

- `mount(el, options) -> { unmount }`; calling it again on the same element
  replaces the previous instance.
- `initialPath` is restricted to same-document paths: absolute URLs and `//`
  prefixes fall back to `/`.
- Embed mode renders the shell without the side navigation and top bar, and
  shows a compact sub-navigation instead.
- React and React DOM are peer-style externals (`react`, `react-dom`,
  `react-dom/client`) and must be provided by the host page.
- Styles are injected once per document and removed when the last instance
  unmounts.

### Theme keys

Only these custom properties are accepted; anything else is dropped:

| Key in `theme`         | Host alias    | Custom property          |
| ---------------------- | ------------- | ------------------------ |
| `--accent-clay`        | `accent`      | `--accent-clay`          |
| `--accent-clay-hover`  | `accentHover` | `--accent-clay-hover`    |
| `--accent-clay-strong` | `accentStrong`| `--accent-clay-strong`   |
| `--accent-clay-soft`   | `accentSoft`  | `--accent-clay-soft`     |
| `--font-sans`          | `font`        | `--font-sans`            |
| `--radius-md`          | `radius`      | `--radius-md`            |

Chart series colours read the `--chart-*` variables from the same token set, so
a theme override applies to tables and charts alike.

## Styles

`src/styles/tokens.css` is copied byte-for-byte from the frozen token set and is
listed in `.prettierignore` so a formatting pass cannot change it. Components
must not contain raw colour literals; use the token variables.

## Build size record

Recorded on each release candidate (`npm run build && npm run build:lib`):

| Artifact                    | Raw      | Gzip     |
| --------------------------- | -------- | -------- |
| `dist/` (all files)         | 520.3 kB | 153.9 kB |
| `dist-lib/` (all files)     | 461.9 kB | 103.9 kB |
| `dist-lib/embed.js` (entry) | 0.2 kB   | 0.1 kB   |

Sizes are decimal kilobytes (1 kB = 1000 bytes): raw is every file in the
directory, gzip is `gzip -9` per file summed over the same set. The numbers are
informational, not a budget; the embed entry re-exports from a hashed chunk
that carries the UI.

## Testing

Vitest with jsdom. Network access is mocked route by route; tests never reach a
real server. `src/test/helpers.tsx` holds the shared fixtures and a `mockFetch`
that fails loudly on an unexpected request.
