import { formatFileSize } from '@/lib/utils';

/** "0 B" rather than a dash: nothing stored is an answer. */
export function bytes(n: number): string {
  return n ? formatFileSize(n) : '0 B';
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

export function message(error: unknown, otherwise: string): string {
  return error instanceof Error && error.message ? error.message : otherwise;
}
