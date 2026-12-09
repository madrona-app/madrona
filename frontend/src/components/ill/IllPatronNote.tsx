/** Whom something is being asked for on interlibrary loan, if for one of the library's patrons (useIllPatron). */
import { Link } from 'react-router-dom';
import type { IllPatron } from '../../hooks/useIllPatron';
import { linkClass } from './illStyles';

export default function IllPatronNote({ orgId, patron, failed, without }: {
  orgId: string;
  patron: IllPatron | null;
  failed: boolean;
  /** This page, for nobody in particular. */
  without: string;
}) {
  if (!patron && !failed) return null;
  return (
    <p className="bg-parchment border border-lichen rounded-lg px-6 py-3 mb-4 text-sm text-ink">
      {patron ? (
        <>
          Borrowing for{' '}
          <Link to={`/organizations/${orgId}/library/patrons/${patron.id}`} className={linkClass}>{patron.name}</Link>
          {patron.card && `, card ${patron.card}`}.{' '}
          <Link to={without} className={linkClass}>Not for them</Link>
        </>
      ) : 'The patron couldn’t be found, so you’ll need to say who it’s for.'}
    </p>
  );
}
