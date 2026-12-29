import { useQuery } from '@tanstack/react-query';
import { apiFetch } from '../../lib/apiClient';

export interface OrganizationNotice {
  text: string;
  links: { label: string; url: string }[];
}

export interface Organization {
  organization_id: string;
  name: string;
  slug: string;
  created_at: string | null;
  user_count: number;
  storage: {
    media_bytes: number;
    db_bytes: number;
    search_bytes: number;
    total_used_bytes: number;
    limit_gb: number;
    usage_percent: number;
    metered_at: string | null;
  };
  apps: { key: string; display_name: string }[];
  /** Whether anyone can use it: active, inactive or suspended. */
  organization_status: string;
  is_internal: boolean;
  is_demo: boolean;
  timezone: string | null;
  notice: OrganizationNotice | null;
}

const ORGANIZATIONS_KEY = ['installation', 'organizations'];

/** Every organization on this installation, without the one that only holds Madrona's defaults. */
export function useOrganizations() {
  return useQuery({
    queryKey: ORGANIZATIONS_KEY,
    queryFn: ({ signal }) =>
      apiFetch<{ organizations: Organization[] }>('/platform/organizations', { signal }),
    select: (data) => data.organizations.filter((o) => !o.is_internal),
  });
}

export interface Application {
  key: string;
  display_name: string;
  description: string | null;
  status: string | null;
}

export function useApplications() {
  return useQuery({
    queryKey: ['installation', 'applications'],
    queryFn: ({ signal }) => apiFetch<{ applications: Application[] }>('/platform/applications', { signal }),
    select: (data) => data.applications.filter((a) => !a.status || a.status === 'active'),
    staleTime: 5 * 60_000,
  });
}

export interface ServiceStatus {
  status: string;
  details?: Record<string, unknown> | null;
}

export interface ServerStatus {
  environment: { app_env: string; version: string };
  feature_flags: Record<string, boolean>;
  services: Record<string, ServiceStatus>;
}

export function useServerStatus() {
  return useQuery({
    queryKey: ['installation', 'server-status'],
    queryFn: ({ signal }) => apiFetch<ServerStatus>('/admin/server-status', { signal }),
    refetchInterval: 30_000,
  });
}

export interface SetupJob {
  job_id: string;
  status: string;
  organization_slug: string | null;
  organization_id: string | null;
  admin_email: string | null;
  current_step: string | null;
  error_step: string | null;
  created_at: string | null;
}

export interface SetupJobs {
  items: SetupJob[];
  total: number;
}
