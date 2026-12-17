export interface DiffLine {
  kind: 'ctx' | 'add' | 'del';
  text: string;
}

export interface SplitRow {
  left?: { kind: 'ctx' | 'del'; text: string };
  right?: { kind: 'ctx' | 'add'; text: string };
}

const MAX_CELLS = 250_000;

/** Line-level diff with a plain longest-common-subsequence walk. */
export function diffLines(before: string, after: string): DiffLine[] {
  const a = before.split('\n');
  const b = after.split('\n');
  if (a.length * b.length > MAX_CELLS) {
    return [
      ...a.map((text): DiffLine => ({ kind: 'del', text })),
      ...b.map((text): DiffLine => ({ kind: 'add', text })),
    ];
  }
  const rows = a.length + 1;
  const cols = b.length + 1;
  const table = new Uint16Array(rows * cols);
  const at = (i: number, j: number) => i * cols + j;
  for (let i = a.length - 1; i >= 0; i -= 1) {
    for (let j = b.length - 1; j >= 0; j -= 1) {
      table[at(i, j)] =
        a[i] === b[j]
          ? table[at(i + 1, j + 1)] + 1
          : Math.max(table[at(i + 1, j)], table[at(i, j + 1)]);
    }
  }
  const output: DiffLine[] = [];
  let i = 0;
  let j = 0;
  while (i < a.length && j < b.length) {
    if (a[i] === b[j]) {
      output.push({ kind: 'ctx', text: a[i] });
      i += 1;
      j += 1;
    } else if (table[at(i + 1, j)] >= table[at(i, j + 1)]) {
      output.push({ kind: 'del', text: a[i] });
      i += 1;
    } else {
      output.push({ kind: 'add', text: b[j] });
      j += 1;
    }
  }
  while (i < a.length) {
    output.push({ kind: 'del', text: a[i] });
    i += 1;
  }
  while (j < b.length) {
    output.push({ kind: 'add', text: b[j] });
    j += 1;
  }
  return output;
}

/** Pair deletions and additions into side-by-side rows. */
export function toSplitRows(lines: DiffLine[]): SplitRow[] {
  const rows: SplitRow[] = [];
  let index = 0;
  while (index < lines.length) {
    const line = lines[index];
    if (line.kind === 'ctx') {
      rows.push({
        left: { kind: 'ctx', text: line.text },
        right: { kind: 'ctx', text: line.text },
      });
      index += 1;
      continue;
    }
    const deletions: string[] = [];
    const additions: string[] = [];
    while (index < lines.length && lines[index].kind !== 'ctx') {
      if (lines[index].kind === 'del') deletions.push(lines[index].text);
      else additions.push(lines[index].text);
      index += 1;
    }
    const height = Math.max(deletions.length, additions.length);
    for (let row = 0; row < height; row += 1) {
      const next: SplitRow = {};
      if (deletions[row] !== undefined) next.left = { kind: 'del', text: deletions[row] };
      if (additions[row] !== undefined) next.right = { kind: 'add', text: additions[row] };
      rows.push(next);
    }
  }
  return rows;
}

export interface SplitDiffProps {
  before: string;
  after: string;
  label: string;
}

/** Two aligned columns; every line carries a readable `+`/`−`/space prefix. */
export function SplitDiff({ before, after, label }: SplitDiffProps) {
  const rows = toSplitRows(diffLines(before, after));
  return (
    <div className="ds-split-diff" role="group" aria-label={label}>
      {rows.map((row, index) => {
        const leftPrefix = row.left?.kind === 'del' ? '−' : ' ';
        const rightPrefix = row.right?.kind === 'add' ? '+' : ' ';
        return (
          <div className="ds-sd-row" key={index}>
            <span
              className="ds-diff-line"
              data-kind={row.left?.kind ?? 'empty'}
              data-prefix={leftPrefix}
            >
              <span className="sr-only">{row.left?.kind === 'del' ? '删除行：' : ''}</span>
              {row.left?.text ?? ''}
            </span>
            <span
              className="ds-diff-line"
              data-kind={row.right?.kind ?? 'empty'}
              data-prefix={rightPrefix}
            >
              <span className="sr-only">{row.right?.kind === 'add' ? '新增行：' : ''}</span>
              {row.right?.text ?? ''}
            </span>
          </div>
        );
      })}
    </div>
  );
}
