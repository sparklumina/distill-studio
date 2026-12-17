/**
 * Read-only access to the pipeline's lineage database (`work_root/state.sqlite`).
 *
 * The Python engine owns every write; `status` only needs a small summary. The
 * `node:sqlite` built-in is still experimental and gated behind a flag on some
 * Node versions, so the read runs in a short-lived child process. Any failure
 * degrades to the pre-lineage `unavailable` shape instead of failing `status`.
 */

import { spawnSync } from 'node:child_process';

const READER = `
const [file] = process.argv.slice(1);
try {
  const { DatabaseSync } = require('node:sqlite');
  const db = new DatabaseSync(file, { readOnly: true });
  const runs = db
    .prepare(
      'SELECT id, status, verdict, started_at, data_version_id FROM runs ' +
        'ORDER BY created_at DESC, rowid DESC LIMIT 5',
    )
    .all();
  const versions = db.prepare('SELECT count(*) AS count FROM data_versions').get();
  console.log(
    JSON.stringify({
      runs: runs.map((row) => ({
        id: row.id,
        status: row.status,
        verdict: row.verdict ?? null,
        started_at: row.started_at ?? null,
        data_version: row.data_version_id ?? null,
      })),
      data_versions: Number(versions?.count ?? 0),
    }),
  );
} catch (error) {
  console.error(String((error && error.message) || error));
  process.exit(1);
}
`;

/**
 * Summarise the lineage database.
 * @param {string} statePath absolute path to state.sqlite
 * @returns {{ok: boolean, runs: object[], data_versions: number, error: string|null}}
 */
export function readStateSummary(statePath) {
  const result = spawnSync(
    process.execPath,
    ['--experimental-sqlite', '--no-warnings', '-e', READER, statePath],
    { encoding: 'utf8', timeout: 20000 },
  );
  if (result.status !== 0) {
    const detail = String(result.stderr ?? '')
      .trim()
      .split('\n')[0];
    return {
      ok: false,
      runs: [],
      data_versions: 0,
      error: detail || result.error?.message || 'The state database could not be read.',
    };
  }
  try {
    const parsed = JSON.parse(String(result.stdout ?? '').trim());
    return {
      ok: true,
      runs: Array.isArray(parsed.runs) ? parsed.runs : [],
      data_versions: Number(parsed.data_versions ?? 0),
      error: null,
    };
  } catch (error) {
    return {
      ok: false,
      runs: [],
      data_versions: 0,
      error: String(error.message ?? error),
    };
  }
}
