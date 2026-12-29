import { Suspense } from 'react';
import { configure, render } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { vi } from 'vitest';
import { InstallationRoutes } from '../../../AdminApp';
import { apiFetch } from '../../../lib/apiClient';
import { useAuth } from '../../../hooks/useAuth';
import type { Organization } from '../../../pages/installation/api';

// Each page is loaded when it's first opened, which can take over a second on a
// busy machine.
configure({ asyncUtilTimeout: 4000 });

export function organization(o: Partial<Organization> & { organization_id: string; name: string }): Organization {
  return {
    slug: o.name.toLowerCase().replace(/ /g, '-'),
    created_at: '2026-10-05T12:00:00Z',
    user_count: 3,
    storage: {
      media_bytes: 4_000_000, db_bytes: 1_000_000, search_bytes: 0, total_used_bytes: 5_000_000,
      limit_gb: 10_240, usage_percent: 0.1, metered_at: '2026-12-28T01:30:00Z',
    },
    apps: [{ key: 'collections', display_name: 'Collections' }],
    organization_status: 'active',
    is_internal: false,
    is_demo: false,
    timezone: 'America/New_York',
    notice: null,
    ...o,
  };
}

export const MUSEUM = organization({ organization_id: 'org-museum', name: 'Harbor Museum' });
export const LIBRARY = organization({ organization_id: 'org-library', name: 'Riverside Library' });

type Answers = Record<string, unknown>;

const USUAL: Answers = {
  'GET /platform/organizations': {
    organizations: [MUSEUM, LIBRARY, organization({ organization_id: 'org-defaults', name: 'System Defaults', is_internal: true })],
  },
  'GET /platform/applications': {
    applications: [
      { key: 'collections', display_name: 'Collections', description: 'Objects', status: 'active' },
      { key: 'library', display_name: 'Library', description: 'Books', status: 'active' },
    ],
  },
  'GET /timezones': { timezones: ['America/New_York', 'Europe/Paris'], default: 'UTC' },
};

/**
 * The server, by method and path without its query. An Error is thrown; a
 * function is given the body and the query.
 */
export function serve(answers: Answers) {
  const all = { ...USUAL, ...answers };
  vi.mocked(apiFetch).mockImplementation(async (url: string, options?: RequestInit) => {
    const [path, query = ''] = url.split('?');
    const key = `${options?.method ?? 'GET'} ${path}`;
    if (!(key in all)) throw new Error(`No answer for ${key}`);
    let answer = all[key];
    if (typeof answer === 'function') {
      answer = answer(options?.body ? JSON.parse(String(options.body)) : undefined, new URLSearchParams(query));
    }
    if (answer instanceof Error) throw answer;
    return answer as never;
  });
}

/** What was sent to one address, latest last. */
export function sent(key: string): unknown[] {
  return vi.mocked(apiFetch).mock.calls
    .filter(([url, options]) => `${options?.method ?? 'GET'} ${url.split('?')[0]}` === key)
    .map(([, options]) => (options?.body ? JSON.parse(String(options.body)) : undefined));
}

export function open(path: string) {
  vi.mocked(useAuth).mockReturnValue({
    user: { user_id: 'user-1', name: 'Ada', email: 'ada@example.org' },
    activeOrganizationId: 'org-museum',
    isPlatformAdmin: true,
    isAuthenticated: true,
    isLoading: false,
    logout: vi.fn(),
  } as unknown as ReturnType<typeof useAuth>);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Suspense>
          <InstallationRoutes />
        </Suspense>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
