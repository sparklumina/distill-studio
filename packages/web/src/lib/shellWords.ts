/**
 * Split a pasted command into argv without invoking a shell.
 *
 * Supports single and double quotes plus backslash escapes outside single
 * quotes. Returns `null` for an unterminated quote so the UI can explain the
 * problem instead of sending a half-parsed command.
 */
export function parseShellWords(text: string): string[] | null {
  const words: string[] = [];
  let current = '';
  let started = false;
  let quote: '"' | "'" | null = null;

  for (let index = 0; index < text.length; index += 1) {
    const char = text[index];
    if (quote === "'") {
      if (char === "'") quote = null;
      else current += char;
      started = true;
      continue;
    }
    if (quote === '"') {
      if (char === '"') {
        quote = null;
      } else if (char === '\\' && index + 1 < text.length) {
        index += 1;
        current += text[index];
      } else {
        current += char;
      }
      started = true;
      continue;
    }
    if (char === "'" || char === '"') {
      quote = char;
      started = true;
      continue;
    }
    if (char === '\\' && index + 1 < text.length) {
      index += 1;
      current += text[index];
      started = true;
      continue;
    }
    if (/\s/.test(char)) {
      if (started) {
        words.push(current);
        current = '';
        started = false;
      }
      continue;
    }
    current += char;
    started = true;
  }

  if (quote !== null) return null;
  if (started) words.push(current);
  return words;
}
