/**
 * Fields whose name, title-cased, would read wrongly. A patron's PIN is kept
 * only as a hash, and its history says just that the PIN changed.
 */
const FIELD_NAMES: Record<string, string> = {
  pin_hash: 'PIN',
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
