/**
 * A CSV file cut into parts of so many rows, each with the file's first line
 * (its column names), for loads that take a part at a time
 * (LibraryMovePage). A quoted cell may hold line breaks and quotes ("" for
 * one), so rows are found as a CSV reader finds them, not line by line.
 */

export interface CsvPart {
  /** The header line, then the part's rows. */
  text: string;
  rows: number;
  /** The line of the whole file the part's first row starts on (the header is line 1). */
  firstLine: number;
}

/** The rows of ``text`` after its first, in parts of at most ``perPart``. Empty lines are left out. */
export function csvParts(text: string, perPart: number): CsvPart[] {
  const body = text.charCodeAt(0) === 0xfeff ? text.slice(1) : text;
  const records: { text: string; line: number }[] = [];
  let start = 0;
  let line = 1;
  let startLine = 1;
  let quoted = false;
  for (let i = 0; i <= body.length; i += 1) {
    const ch = body[i];
    if (ch === '"') {
      quoted = !quoted;
    } else if ((ch === '\n' && !quoted) || i === body.length) {
      const record = body.slice(start, i).replace(/\r$/, '');
      records.push({ text: record, line: startLine });
      start = i + 1;
      startLine = line + 1;
    }
    if (ch === '\n') line += 1;
  }
  const [header, ...rows] = records;
  if (!header) return [];
  const filled = rows.filter((r) => r.text.trim() !== '');
  const parts: CsvPart[] = [];
  for (let i = 0; i < filled.length; i += perPart) {
    const chunk = filled.slice(i, i + perPart);
    parts.push({
      text: `${[header.text, ...chunk.map((r) => r.text)].join('\n')}\n`,
      rows: chunk.length,
      firstLine: chunk[0].line,
    });
  }
  return parts;
}
