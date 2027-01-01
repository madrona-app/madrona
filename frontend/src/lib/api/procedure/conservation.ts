/**
 * Conservation Treatments API
 */
import { apiFetch, validate, buildQueryString } from '../_utils';
import {
  ConservationTreatmentSchema,
  PaginatedConservationTreatmentsSchema,
} from '../../schemas';
import type {
  ConservationTreatment,
  PaginatedConservationTreatments,
} from '../../schemas';

export async function getConservationTreatments(
  organizationId: string,
  params?: {
    q?: string;
    limit?: number;
    offset?: number;
    object_id?: string;
    status?: string;
    treatment_type?: string;
  }
): Promise<PaginatedConservationTreatments> {
  const query = buildQueryString(params || {});
  const data = await apiFetch(`/organizations/${organizationId}/collections/conservation${query}`);
  return validate(PaginatedConservationTreatmentsSchema, data);
}

export async function getConservationTreatment(
  organizationId: string,
  treatmentId: string
): Promise<ConservationTreatment> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/conservation/${treatmentId}`);
  return validate(ConservationTreatmentSchema, data);
}

export async function createConservationTreatment(
  organizationId: string,
  treatment: Partial<ConservationTreatment>
): Promise<ConservationTreatment> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/conservation`, {
    method: 'POST',
    body: JSON.stringify(treatment),
  });
  return validate(ConservationTreatmentSchema, data);
}

export async function updateConservationTreatment(
  organizationId: string,
  treatmentId: string,
  updates: Partial<ConservationTreatment>
): Promise<ConservationTreatment> {
  const data = await apiFetch(`/organizations/${organizationId}/collections/conservation/${treatmentId}`, {
    method: 'PUT',
    body: JSON.stringify(updates),
  });
  return validate(ConservationTreatmentSchema, data);
}

