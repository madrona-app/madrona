/**
 * An object's public page: by its number, or by its id where it has none or
 * the number holds a slash, as 1985/12 does. A slash, even written %2F, ends
 * that part of an address, so the page was never found. The backend writes the
 * same address (public_object_path in services/discovery_service.py).
 */
export function objectPath(
  orgSlug: string | undefined,
  object: { object_number?: string | null; object_id: string },
): string {
  const number = object.object_number;
  const name = number && !number.includes('/') ? encodeURIComponent(number) : object.object_id;
  return `/c/${orgSlug}/objects/${name}`;
}
