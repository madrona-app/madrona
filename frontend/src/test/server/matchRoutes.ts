/** Whether the server answers a call, by its own list of addresses (api-routes.txt). */
import type { ServerCall } from './serverCalls.ts';

interface Route { method: string; parts: string[]; token: boolean }

export type Verdict = 'ok' | 'no such address' | 'wrong method' | 'no token' | 'not read';

export function parseRoutes(list: string): Route[] {
  return list.trim().split('\n').map((line) => {
    const [method, address, token] = line.split(' ');
    return { method, parts: address.split('/').slice(1), token: token === 'token' };
  });
}

/** Does this part of an address fit this part of a route? */
function fits(part: string, route: string): boolean {
  if (/^\{[^}]+\}$/.test(route)) return part !== '';
  const open = route.includes('{');
  if (!open && !part.includes('*')) return part === route;
  // "{id}.pdf", or "*.pdf" in a call. An unknown part doesn't fit a fixed word:
  // it may be one, but then nothing was checked.
  if (!open) return false;
  return new RegExp(`^${route.split(/\{[^}]+\}/).map((s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('.+')}$`).test(part);
}

export function matchRoutes(routes: Route[]): (call: Omit<ServerCall, 'at'>) => Verdict {
  const byLength = new Map<number, Route[]>();
  for (const r of routes) byLength.set(r.parts.length, [...(byLength.get(r.parts.length) ?? []), r]);
  // "{path:path}" takes the rest of the address, however long.
  const rest = routes.filter((r) => /:path\}$/.test(r.parts.at(-1)!));
  return ({ method, address, token }) => {
    const parts = address.split('/').slice(1);
    if (!/^\/(api|public)\/[\w-]/.test(address)) return 'not read';
    const there = [
      ...(byLength.get(parts.length) ?? []).filter((r) => r.parts.every((p, i) => fits(parts[i], p))),
      ...rest.filter((r) => parts.length > r.parts.length && r.parts.slice(0, -1).every((p, i) => fits(parts[i], p))),
    ];
    if (!there.length) return 'no such address';
    if (method === '?') return 'ok';
    // Of two that fit, the server takes the one with fewer parameters in it.
    const [answered] = there.filter((r) => r.method === method)
      .sort((a, b) => a.parts.filter((p) => p.includes('{')).length - b.parts.filter((p) => p.includes('{')).length);
    if (!answered) return 'wrong method';
    return answered.token && !token ? 'no token' : 'ok';
  };
}
