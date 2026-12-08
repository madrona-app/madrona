import { describe, it, expect } from 'vitest';
import { appOnlyRoleKeys, appRoleChoices, mainRoleChoices } from '../../lib/roleChoices';

const roles = ['admin', 'viewer', 'platform_admin', 'library_admin', 'library_cataloger', 'library_circulation', 'ill_admin', 'ill_staff', 'custom']
  .map((role_key) => ({ role_key }));
const keys = (rs: { role_key: string }[]) => rs.map((r) => r.role_key);

describe('roleChoices', () => {
  it('offers no app-only role, nor platform admin, as a role in the organization', () => {
    expect(keys(mainRoleChoices(roles))).toEqual(['admin', 'viewer', 'custom']);
  });

  it('offers the Library’s staff roles in the Library app only', () => {
    expect(keys(appRoleChoices(roles, 'library'))).toEqual(
      ['admin', 'viewer', 'library_admin', 'library_cataloger', 'library_circulation', 'custom']);
    expect(keys(appRoleChoices(roles, 'collections'))).toEqual(['admin', 'viewer', 'custom']);
    expect(appOnlyRoleKeys('library')).toEqual(['library_admin', 'library_cataloger', 'library_circulation']);
    expect(appOnlyRoleKeys('media')).toEqual([]);
  });

  it('offers interlibrary loan’s staff roles in Bridge only', () => {
    expect(keys(appRoleChoices(roles, 'bridge'))).toEqual(['admin', 'viewer', 'ill_admin', 'ill_staff', 'custom']);
    expect(appOnlyRoleKeys('bridge')).toEqual(['ill_admin', 'ill_staff']);
  });
});
