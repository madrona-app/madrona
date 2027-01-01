/**
 * Deaccessions API
 */
import { apiFetch, validate, buildQueryString } from '../_utils';
import {
  DeaccessionSchema,
  PaginatedDeaccessionsSchema,
} from '../../schemas';
import type {
  Deaccession,
  PaginatedDeaccessions,
} from '../../schemas';

export async function getDeaccessions(
  organizationId: string,
  params?: {
    q?: string;
    limit?: number;
    offset?: number;
    status?: string;
    reason?: string;
  }
): Promise<PaginatedDeaccessions> {
  const query = buildQueryString(params || {});
  const data = await apiFetch(`/organizations/${organizationId}/collections/deaccessions${query}`);
  return validate(PaginatedDeaccessionsSchema, data);
}

export async function getDeaccession(
  organizationId: string,
  deaccessionId: string
): Promise<Deaccession> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/deaccessions/${deaccessionId}`);
  return validate(DeaccessionSchema, data);
}

export async function createDeaccession(
  organizationId: string,
  deaccession: Partial<Deaccession>
): Promise<Deaccession> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/deaccessions`, {
    method: 'POST',
    body: JSON.stringify(deaccession),
  });
  return validate(DeaccessionSchema, data);
}

export async function updateDeaccession(
  organizationId: string,
  deaccessionId: string,
  updates: Partial<Deaccession>
): Promise<Deaccession> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/deaccessions/${deaccessionId}`, {
    method: 'PUT',
    body: JSON.stringify(updates),
  });
  return validate(DeaccessionSchema, data);
}

export async function rollbackDeaccession(
  organizationId: string,
  deaccessionId: string,
  targetStatus: string,
  reason: string
): Promise<Deaccession> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/deaccessions/${deaccessionId}/rollback`, {
    method: 'POST',
    body: JSON.stringify({ target_status: targetStatus, reason }),
  });
  return validate(DeaccessionSchema, data);
}

