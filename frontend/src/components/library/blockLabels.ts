/**
 * Patron blocks in desk words: what a block's state is today and when it
 * runs. Kept out of the .tsx files so those export components only.
 */
import type { LibraryPatronBlock, PatronBlockState } from '../../lib/api/library';
import { formatDateShort, formatDayShort } from '@/lib/formatters';

export const BLOCK_STATE_LABELS: Record<PatronBlockState, string> = {
  in_force: 'In force',
  upcoming: 'To come',
  ended: 'Ended',
  lifted: 'Lifted',
};

/** A block stops the patron now or will: it can be changed or lifted. */
export const isCurrent = (block: LibraryPatronBlock) => block.state === 'in_force' || block.state === 'upcoming';

/** "From 1 Dec 2026 until it is lifted", "From 1 Dec 2026 to 31 Dec 2026". */
export function blockPeriod(block: LibraryPatronBlock): string {
  const from = `From ${formatDayShort(block.starts_on)}`;
  return block.ends_on ? `${from} to ${formatDayShort(block.ends_on)}` : `${from} until it is lifted`;
}

/** "Lifted 30 Nov 2026 by Sam Lee" */
export function liftedLine(block: LibraryPatronBlock): string | null {
  if (!block.lifted_at) return null;
  const by = block.lifted_by ? ` by ${block.lifted_by}` : '';
  return `Lifted ${formatDateShort(block.lifted_at)}${by}`;
}
