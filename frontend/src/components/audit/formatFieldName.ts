/**
 * Fields whose name, title-cased, would read wrongly. A patron's PIN and a
 * self-check machine's password are kept only as hashes, and their history
 * says just that they changed.
 */
const FIELD_NAMES: Record<string, string> = {
  pin_hash: 'PIN',
  password_hash: 'Password',
};

/**
 * Convert a snake_case field name to Title Case for display.
 * e.g. "object_title" → "Object Title"
 */
export function formatFieldName(name: string): string {
  return FIELD_NAMES[name] ?? name
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (l) => l.toUpperCase());
}
