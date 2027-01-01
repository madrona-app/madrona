import { apiFetch, buildQueryString, validate } from './_utils';
import { z } from 'zod';
import {
  RelationshipDefinitionListResponseSchema,
  RelationshipDefinitionSchema,
  EntityRelationshipListResponseSchema,
  EntityRelationshipSchema,
  RelationshipAnalyticsSchema,
} from '../schemas';

// =============================================================================
// Relationship Definitions
// =============================================================================

export interface RelationshipDefinition {
  definition_id: string;
  organization_id: string;
  name: string;
  description: string | null;
  relationship_type: string;
  source_dataset_id: string | null;
  source_entity_type: string | null;
  source_field_path: string;
  target_dataset_id: string | null;
  target_entity_type: string | null;
  target_field_path: string;
  match_transform: 'exact' | 'lowercase' | 'trim' | 'normalize_whitespace' | 'normalize_id';
  case_sensitive: boolean;
  enabled: boolean;
  auto_link_on_ingest: boolean;
  bidirectional: boolean;
  inverse_relationship_type: string | null;
  created_by_user_id: string | null;
  created_at: string;
  updated_at: string;
}

export interface RelationshipDefinitionListResponse {
  items: RelationshipDefinition[];
  limit: number;
  offset: number;
  total: number;
}

export interface RelationshipDefinitionCreateRequest {
  name: string;
  description?: string;
  relationship_type: string;
  source_dataset_id?: string;
  source_entity_type?: string;
  source_field_path: string;
  target_dataset_id?: string;
  target_entity_type?: string;
  target_field_path: string;
  match_transform?: 'exact' | 'lowercase' | 'trim' | 'normalize_whitespace' | 'normalize_id';
  case_sensitive?: boolean;
  enabled?: boolean;
  auto_link_on_ingest?: boolean;
  bidirectional?: boolean;
  inverse_relationship_type?: string;
}

export interface RelationshipDefinitionUpdateRequest {
  name?: string;
  description?: string;
  relationship_type?: string;
  source_field_path?: string;
  target_field_path?: string;
  match_transform?: 'exact' | 'lowercase' | 'trim' | 'normalize_whitespace' | 'normalize_id';
  case_sensitive?: boolean;
  enabled?: boolean;
  auto_link_on_ingest?: boolean;
  bidirectional?: boolean;
  inverse_relationship_type?: string;
}

export async function getRelationshipDefinitions(
  params?: { dataset_id?: string; enabled?: boolean; limit?: number; offset?: number }
): Promise<RelationshipDefinitionListResponse> {
  const query = buildQueryString(params || {});
  const data = await apiFetch(`/relationship-definitions${query}`);
  return validate(RelationshipDefinitionListResponseSchema, data) as any;
}

export async function getRelationshipDefinition(
  definitionId: string
): Promise<{ definition: RelationshipDefinition }> {
  const data = await apiFetch(`/relationship-definitions/${definitionId}`);
  return validate(z.object({ definition: RelationshipDefinitionSchema }).passthrough(), data) as any;
}

export async function createRelationshipDefinition(
  body: RelationshipDefinitionCreateRequest
): Promise<{ definition: RelationshipDefinition }> {
  const data = await apiFetch('/relationship-definitions', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return validate(z.object({ definition: RelationshipDefinitionSchema }).passthrough(), data) as any;
}

export async function updateRelationshipDefinition(
  definitionId: string,
  body: RelationshipDefinitionUpdateRequest
): Promise<{ definition: RelationshipDefinition }> {
  const data = await apiFetch(`/relationship-definitions/${definitionId}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
  return validate(z.object({ definition: RelationshipDefinitionSchema }).passthrough(), data) as any;
}

export async function deleteRelationshipDefinition(
  definitionId: string
): Promise<void> {
  await apiFetch(`/relationship-definitions/${definitionId}`, {
    method: 'DELETE',
  });
}

export async function evaluateRelationshipDefinition(
  definitionId: string,
  options?: { skip_existing?: boolean }
): Promise<{ created: number; skipped: number; errors: string[] }> {
  const data = await apiFetch(`/relationship-definitions/${definitionId}/evaluate`, {
    method: 'POST',
    body: JSON.stringify(options || {}),
  });
  return validate(z.object({ created: z.number(), skipped: z.number(), errors: z.array(z.string()) }).passthrough(), data);
}

export async function previewRelationshipDefinition(
  definitionId: string,
  options?: { limit?: number }
): Promise<{
  items: Array<{
    source_entity_key: string;
    target_entity_key: string;
    source_value: string;
    target_value: string;
    confidence: number;
  }>;
  has_more: boolean;
}> {
  const data = await apiFetch(`/relationship-definitions/${definitionId}/preview`, {
    method: 'POST',
    body: JSON.stringify(options || {}),
  });
  return validate(z.object({ items: z.array(z.object({}).passthrough()), has_more: z.boolean() }).passthrough(), data) as any;
}

// =============================================================================
// Entity Relationships
// =============================================================================

export interface EntityRelationship {
  relationship_id: string;
  organization_id: string;
  source_entity_key: string;
  source_dataset_id: string | null;
  target_entity_key: string;
  target_dataset_id: string | null;
  relationship_type: string;
  created_by_source: 'manual' | 'migration' | 'rule' | 'auto_link';
  confidence: number | null;
  extra_data: Record<string, any> | null;
  created_at: string;
  created_by_user_id: string | null;
}

export interface EntityRelationshipListResponse {
  items: EntityRelationship[];
  limit: number;
  offset: number;
  total: number;
}

export async function getEntityRelationships(
  entityKey: string,
  organizationId: string,
  params?: { direction?: 'outgoing' | 'incoming' | 'all'; relationship_type?: string; limit?: number; offset?: number }
): Promise<EntityRelationshipListResponse> {
  const query = buildQueryString({ organization_id: organizationId, ...params });
  const data = await apiFetch(`/entities/${encodeURIComponent(entityKey)}/relationships${query}`);
  const page = validate(EntityRelationshipListResponseSchema, data);
  return { ...page, items: page.items.map((item) => item.relationship) } as any;
}

export async function createEntityRelationship(
  body: {
    source_entity_key: string;
    target_entity_key: string;
    relationship_type: string;
    source_dataset_id?: string;
    target_dataset_id?: string;
    confidence?: number;
    extra_data?: Record<string, any>;
  }
): Promise<{ relationship: EntityRelationship }> {
  const data = await apiFetch('/relationships', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return validate(z.object({ relationship: EntityRelationshipSchema }).passthrough(), data) as any;
}

export async function deleteEntityRelationship(
  relationshipId: string
): Promise<void> {
  await apiFetch(`/relationships/${relationshipId}`, {
    method: 'DELETE',
  });
}

export async function getRelationshipTypes(organizationId: string): Promise<{
  organization_id: string;
  relationship_types: Array<{ type: string; count: number }>;
  total_relationships: number;
}> {
  const data = await apiFetch(`/relationship-types?organization_id=${organizationId}`);
  return validate(z.object({ organization_id: z.string(), relationship_types: z.array(z.object({ type: z.string(), count: z.number() })), total_relationships: z.number() }).passthrough(), data);
}

// Relationship analytics
export interface RelationshipAnalytics {
  organization_id: string;
  total_relationships: number;
  by_type: Array<{ type: string; count: number }>;
  by_source: Array<{ source: string; count: number }>;
  top_entities: Array<{ entity_key: string; label: string; relationship_count: number }>;
  recent_relationships: EntityRelationship[];
}

export async function getRelationshipAnalytics(organizationId: string): Promise<RelationshipAnalytics> {
  const data = await apiFetch(`/relationships/analytics?organization_id=${organizationId}`);
  return validate(RelationshipAnalyticsSchema, data) as any;
}
