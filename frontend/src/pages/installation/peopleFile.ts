/** People to add, read from a file saved out of a spreadsheet. */
export interface NewPerson {
  email: string;
  name: string;
  role: 'member' | 'admin';
}

export const MOST_AT_ONCE = 500;

/** The cells of a comma, semicolon or tab separated file, with quoted ones that may hold any of those. */
function cells(text: string): string[][] {
  const firstLine = text.slice(0, text.search(/\r?\n|$/));
  const separator = ['\t', ';', ','].find((s) => firstLine.includes(s)) ?? ',';
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = '';
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (quoted) {
      if (c !== '"') cell += c;
      else if (text[i + 1] === '"') cell += text[++i];
      else quoted = false;
    } else if (c === '"' && !cell.trim()) {
      cell = '';
      quoted = true;
    } else if (c === separator || c === '\n') {
      row.push(cell.trim());
      cell = '';
      if (c === '\n') {
        rows.push(row);
        row = [];
      }
    } else {
      cell += c;
    }
  }
  rows.push([...row, cell.trim()]);
  return rows.filter((r) => r.some(Boolean));
}

/** Who's in the file, and what's wrong with the lines that can't be used. */
export function readPeople(text: string): { people: NewPerson[]; problems: string[] } {
  const rows = cells(text.replace(/^\uFEFF/, ''));
  const heading = rows[0]?.map((c) => c.toLowerCase()) ?? [];
  const headed = heading.includes('email');
  const column = (name: string, otherwise: number) => (headed ? heading.indexOf(name) : otherwise);
  const [email, name, role] = [column('email', 0), column('name', 1), column('role', 2)];

  const people: NewPerson[] = [];
  const problems: string[] = [];
  const seen = new Set<string>();
  rows.slice(headed ? 1 : 0).forEach((row, i) => {
    const line = i + (headed ? 2 : 1);
    const person = { email: (row[email] ?? '').toLowerCase(), name: row[name] ?? '', role: (row[role] ?? '').toLowerCase() };
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(person.email)) {
      problems.push(`Line ${line}: ${person.email ? `“${person.email}” is not an email address` : 'no email address'}`);
    } else if (!person.name) {
      problems.push(`Line ${line}: no name for ${person.email}`);
    } else if (!['', 'member', 'admin'].includes(person.role)) {
      // Never guess at what someone may do.
      problems.push(`Line ${line}: “${person.role}” is not a role; use member or admin`);
    } else if (seen.has(person.email)) {
      problems.push(`Line ${line}: ${person.email} is there twice`);
    } else {
      seen.add(person.email);
      people.push({ ...person, role: person.role === 'admin' ? 'admin' : 'member' });
    }
  });
  return { people, problems };
}
