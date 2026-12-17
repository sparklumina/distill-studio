/** Trigger a client-side file download without leaving the page. */
export function downloadText(filename: string, text: string, mime = 'text/plain'): void {
  if (typeof document === 'undefined') return;
  const blob = new Blob([text], { type: `${mime};charset=utf-8` });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement('a');
  anchor.href = url;
  anchor.download = filename;
  anchor.rel = 'noopener';
  document.body.appendChild(anchor);
  anchor.click();
  document.body.removeChild(anchor);
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * A neutral file name for a report download. The browser strips directory
 * components, but a run id containing `..` must not survive as a traversal
 * shape either, so dots are collapsed and edge punctuation removed.
 */
export function reportFileName(runId: string): string {
  const safe = runId
    .replace(/[^A-Za-z0-9._-]+/g, '-')
    .replace(/\.{2,}/g, '.')
    .replace(/^[.-]+|[.-]+$/g, '');
  return `REPORT-${safe || 'run'}.md`;
}
