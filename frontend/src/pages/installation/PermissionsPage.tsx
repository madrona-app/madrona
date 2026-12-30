import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ChevronDown, ChevronRight, ShieldCheck } from 'lucide-react';
import { apiFetch } from '../../lib/apiClient';
import Checkbox from '../../components/Checkbox';
import ConfirmDialog from '../../components/ConfirmDialog';
import { EmptyState } from '../../components/ui/EmptyState';
import { Loaded, Page } from '../../components/installation/parts';
import { message } from '../../components/installation/text';

interface Role {
  role_id: string;
  role_key: string;
  display_name: string;
  /** False for a role one organization made for itself. */
  is_system: boolean;
  /** The keys of the roles whose permissions it has as well as its own. */
  inherits_from: string[];
}

interface Permission {
  permission_id: string;
  permission_key: string;
  display_name: string;
  description: string | null;
  /** The keys of the roles that have it. */
  roles: string[];
}

interface Matrix {
  roles: Role[];
  scopes: { scope: string; permissions: Permission[] }[];
}

interface Change {
  role: Role;
  permission: Permission;
  give: boolean;
}

const KEY = ['installation', 'permissions'];
/** Whoever has it runs the installation: worth a second look before it's given. */
const RUNS_INSTALLATION = 'platform.admin';

function scopeName(scope: string): string {
  const words = scope.replace(/_/g, ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function Scope({ scope, permissions, roles, open, onToggle, onChange, busy }: {
  scope: string;
  permissions: Permission[];
  roles: Role[];
  open: boolean;
  onToggle: () => void;
  onChange: (change: Change) => void;
  busy: Change | null;
}) {
  return (
    <tbody>
      <tr className="border-t border-lichen bg-stone/50">
        <th scope="rowgroup" colSpan={roles.length + 1} className="p-0 text-left font-medium">
          <button
            type="button"
            aria-expanded={open}
            onClick={onToggle}
            className="sticky left-0 flex items-center gap-2 px-4 py-2 text-ink focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-bark/30"
          >
            {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronRight size={16} aria-hidden="true" />}
            {scopeName(scope)}
            <span className="text-xs font-normal text-archive">{permissions.length}</span>
          </button>
        </th>
      </tr>
      {open &&
        permissions.map((p) => (
          <tr key={p.permission_id} className="border-t border-lichen">
            <th scope="row" className="sticky left-0 z-10 min-w-64 max-w-md bg-parchment px-4 py-2 text-left font-normal">
              <span className="block text-ink">{p.display_name}</span>
              {p.description && <span className="block text-xs text-archive">{p.description}</span>}
            </th>
            {roles.map((role) => {
              const from = roles.find((r) => role.inherits_from.includes(r.role_key) && p.roles.includes(r.role_key));
              const has = p.roles.includes(role.role_key) || from !== undefined;
              // The server refuses this one: it would shut everyone out of here.
              const needed = p.permission_key === RUNS_INSTALLATION && role.role_key === 'platform_admin';
              const changing = busy?.role.role_id === role.role_id && busy.permission.permission_id === p.permission_id;
              return (
                <td key={role.role_id} className="px-3 py-2 text-center">
                  <Checkbox
                    checked={changing ? busy.give : has}
                    disabled={busy !== null || from !== undefined || needed}
                    className={from || needed ? 'cursor-not-allowed opacity-40' : undefined}
                    title={from && `Comes with ${from.display_name}`}
                    aria-label={`${role.display_name}: ${p.display_name}${from ? `, which comes with ${from.display_name}` : ''}`}
                    onChange={() => onChange({ role, permission: p, give: !has })}
                  />
                </td>
              );
            })}
          </tr>
        ))}
    </tbody>
  );
}

export default function PermissionsPage() {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState('');
  const [open, setOpen] = useState<string[]>([]);
  const [asking, setAsking] = useState<Change | null>(null);
  const matrix = useQuery({
    queryKey: KEY,
    queryFn: ({ signal }) => apiFetch<Matrix>('/platform/permissions-matrix', { signal }),
  });
  const change = useMutation({
    mutationFn: ({ role, permission, give }: Change) =>
      apiFetch('/platform/role-permissions', {
        method: give ? 'POST' : 'DELETE',
        body: JSON.stringify({ role_id: role.role_id, permission_id: permission.permission_id }),
      }),
    // Until it's read again the box shows what was asked for.
    onSettled: () => queryClient.invalidateQueries({ queryKey: KEY }),
  });

  const wanted = search.trim().toLowerCase();
  const matches = (p: Permission) =>
    !wanted || [p.display_name, p.permission_key, p.description ?? ''].some((words) => words.toLowerCase().includes(wanted));

  return (
    <Page
      icon={ShieldCheck}
      title="Permissions"
      intro="What each of Madrona's own roles may do, in every organization. A greyed tick comes with another role. An organization's administrators can make roles of their own as well."
    >
      <label className="mb-4 flex max-w-sm flex-col gap-1 text-sm text-archive">
        Find a permission
        <input type="search" className="input" value={search} onChange={(e) => setSearch(e.target.value)} />
      </label>
      {change.isError && (
        <p role="alert" className="mb-4 text-sm text-semantic-error">{message(change.error, 'It could not be changed.')}</p>
      )}
      <Loaded query={matrix} failed="The permissions could not be loaded.">
        {({ roles: all, scopes }) => {
          const roles = all.filter((r) => r.is_system);
          const found = scopes.map((s) => ({ ...s, permissions: s.permissions.filter(matches) })).filter((s) => s.permissions.length);
          if (found.length === 0) return <EmptyState icon={ShieldCheck} title="None match" />;
          return (
            <div className="card overflow-x-auto">
              <table className="w-full text-sm">
                <caption className="sr-only">Which roles have each permission</caption>
                <thead>
                  <tr>
                    <th scope="col" className="sticky left-0 z-10 bg-parchment px-4 py-2 text-left font-medium text-archive">Permission</th>
                    {roles.map((r) => (
                      <th key={r.role_id} scope="col" className="whitespace-nowrap px-3 py-2 text-center font-medium text-archive">{r.display_name}</th>
                    ))}
                  </tr>
                </thead>
                {found.map(({ scope, permissions }) => (
                  <Scope
                    key={scope}
                    scope={scope}
                    permissions={permissions}
                    roles={roles}
                    open={Boolean(wanted) || open.includes(scope)}
                    onToggle={() => setOpen((now) => (now.includes(scope) ? now.filter((s) => s !== scope) : [...now, scope]))}
                    onChange={(c) => (c.give && c.permission.permission_key === RUNS_INSTALLATION ? setAsking(c) : change.mutate(c))}
                    busy={change.isPending ? change.variables : null}
                  />
                ))}
              </table>
            </div>
          );
        }}
      </Loaded>
      <ConfirmDialog
        isOpen={asking !== null}
        onClose={() => setAsking(null)}
        onConfirm={() => asking && change.mutate(asking)}
        title="Let this role run the installation?"
        message={`Everyone with the role ${asking?.role.display_name ?? ''}, in any organization, could open this area, and see and change every organization.`}
        confirmText="Let it"
        confirmStyle="danger"
      />
    </Page>
  );
}
