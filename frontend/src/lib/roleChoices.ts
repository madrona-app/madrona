/**
 * Which roles may be given where. Some roles are given only as a person's
 * role in one app (the Library's and interlibrary loan's staff roles), never as their role in the
 * organization nor in another app; platform admin is never given here.
 * The server refuses the same (backend app/permissions/roles.py).
 */
export const APP_OF_APP_ONLY_ROLE: Record<string, string> = {
  library_admin: 'library',
  library_cataloger: 'library',
  library_circulation: 'library',
  ill_admin: 'bridge',
  ill_staff: 'bridge',
};

/** The app-only roles of one app. */
export const appOnlyRoleKeys = (appKey: string): string[] =>
  Object.entries(APP_OF_APP_ONLY_ROLE).filter(([, app]) => app === appKey).map(([key]) => key);

/** Roles that can be someone's role in the organization. */
export function mainRoleChoices<R extends { role_key: string }>(roles: R[]): R[] {
  return roles.filter((r) => r.role_key !== 'platform_admin' && !(r.role_key in APP_OF_APP_ONLY_ROLE));
}

/** Roles that can be someone's role in ``appKey``. */
export function appRoleChoices<R extends { role_key: string }>(roles: R[], appKey: string): R[] {
  return roles.filter((r) => {
    if (r.role_key === 'platform_admin') return false;
    const owner = APP_OF_APP_ONLY_ROLE[r.role_key];
    return owner === undefined || owner === appKey;
  });
}
