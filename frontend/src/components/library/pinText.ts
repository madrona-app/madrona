/**
 * What a patron PIN may be, as the server says it
 * (services/library_patron_pins.py): 4 to 32 letters, digits and
 * punctuation, without spaces, accented letters or "|".
 */
export const PIN_MIN_LENGTH = 4;
export const PIN_MAX_LENGTH = 32;

// Printable ASCII without the space and without "|".
const PIN_RE = /^[!-{}~]+$/;

/** Why `pin` can't be a PIN, or null if it can. */
export function pinProblem(pin: string): string | null {
  if (!pin) return 'Enter a PIN.';
  if (pin.length < PIN_MIN_LENGTH) return `A PIN has at least ${PIN_MIN_LENGTH} characters.`;
  if (pin.length > PIN_MAX_LENGTH) return `A PIN has at most ${PIN_MAX_LENGTH} characters.`;
  if (!PIN_RE.test(pin)) return 'A PIN can have letters, digits and punctuation, but no spaces, accented letters or |.';
  return null;
}
