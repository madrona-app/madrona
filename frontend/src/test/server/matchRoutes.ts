/** Whether the server answers a call, by its own list of addresses (api-routes.txt). */
import type { ServerCall } from './serverCalls.ts';

export interface Route { method: string; address: string; parts: string[]; token: boolean }

export type Verdict = 'ok' | 'no such address' | 'wrong method' | 'no token' | 'not read';

export function parseRoutes(list: string): Route[] {
  return list.trim().split('\n').map((line) => {
    const [method, address, token] = line.split(' ');
    return { method, address, parts: address.split('/').slice(1), token: token === 'token' };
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

/** The routes at a call's address, the one the server would take first. */
export function routesAt(routes: Route[]): (address: string) => Route[] {
  const byLength = new Map<number, Route[]>();
  for (const r of routes) byLength.set(r.parts.length, [...(byLength.get(r.parts.length) ?? []), r]);
  // "{path:path}" takes the rest of the address, however long.
  const rest = routes.filter((r) => /:path\}$/.test(r.parts.at(-1)!));
  return (address) => {
    const parts = address.split('/').slice(1);
    return [
      ...(byLength.get(parts.length) ?? []).filter((r) => r.parts.every((p, i) => fits(parts[i], p))),
      ...rest.filter((r) => parts.length > r.parts.length && r.parts.slice(0, -1).every((p, i) => fits(parts[i], p))),
      // Of two that fit, the server takes the one with fewer parameters in it.
    ].sort((a, b) => a.parts.filter((p) => p.includes('{')).length - b.parts.filter((p) => p.includes('{')).length);
  };
}

export function matchRoutes(routes: Route[]): (call: Omit<ServerCall, 'at'>) => Verdict {
  const at = routesAt(routes);
  return ({ method, address, token }) => {
    if (!/^\/(api|public)\/[\w-]/.test(address)) return 'not read';
    const there = at(address);
    if (!there.length) return 'no such address';
    if (method === '?') return 'ok';
    const answered = there.find((r) => r.method === method);
    if (!answered) return 'wrong method';
    return answered.token && !token ? 'no token' : 'ok';
  };
}
