/**
 * LibraryMovePage — moving a library here from another system, step by
 * step: its records (MARC), its patrons, its copies, the loans still open,
 * and, if it wants its statistics to reach back, its past loans.
 *
 * Route: /organizations/:orgId/library/move
 *
 * Records and patrons load on their own pages; copies and loans (open and past) load here
 * (MoveLoad), each previewed whole and loaded in parts. Each preview counts
 * what it would load, to set beside the old system's own counts.
 * Backend: routers/library_loads.py.
 */
import type { ReactNode } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Truck } from 'lucide-react';
import { PageHeader } from '../../components/ui/PageHeader';
import { usePermissions } from '../../hooks/usePermissions';
import MoveLoad from '../../components/library/MoveLoad';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const step = 'bg-parchment border border-lichen rounded-lg px-4 sm:px-6 py-4 space-y-3';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

/** What a file's columns are, to open when making one. */
function Columns({ needs, children }: { needs: string; children: ReactNode }) {
  return (
    <details className="text-sm text-ink">
      <summary className={`${linkClass} cursor-pointer w-fit`}>What the file needs</summary>
      <p className="mt-2"><strong>Needed:</strong> {needs}.</p>
      <p className="mt-2"><strong>Read if there:</strong></p>
      <ul className="list-disc pl-5 space-y-1 mt-1">{children}</ul>
    </details>
  );
}

export default function LibraryMovePage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const canCopies = hasPermission('library.create');
  const canLoans = hasPermission('library.circulation.manage');

  return (
    <div className="max-w-6xl mx-auto">
      <PageHeader
        icon={Truck}
        title="Move from another system"
        intro="In this order. You see what each file would do before anything changes, and loading one twice does no harm."
      />

      <ol className="space-y-4">
        <li className={step}>
          <h2 className="text-lg font-medium text-ink">1. Records</h2>
          <p className="text-sm text-ink">
            First set up the <Link to={`${base}/locations`} className={linkClass}>shelving locations</Link> and{' '}
            <Link to={`${base}/types`} className={linkClass}>material and loan types</Link>, with the old system&rsquo;s
            codes. Then export the catalog as MARC and{' '}
            <Link to={`${base}/import`} className={linkClass}>import the records</Link>, up to 5,000 a file.
          </p>
        </li>
        <li className={step}>
          <h2 className="text-lg font-medium text-ink">2. Patrons</h2>
          <p className="text-sm text-ink">
            <Link to={`${base}/patrons/load`} className={linkClass}>Load the patrons</Link> from a CSV file, matched by
            card number.
          </p>
        </li>
        <li className={step}>
          <h2 className="text-lg font-medium text-ink">3. Copies</h2>
          <p className="text-sm text-ink">
            A CSV file with a line for each copy. A Koha items export loads as it is. A copy on loan loads as available:
            step 4 lends it.
          </p>
          <Columns needs="Barcode, and one of Record number (the old system’s), ISBN, LCCN or OCLC number">
            <li>Location: its code, name or path. Branch: which, of two locations with one name</li>
            <li>Call number, Copy number, Enumeration, Chronology, Condition</li>
            <li>Material type, Loan type: code or name</li>
            <li>Status: available, in processing, missing or lost</li>
            <li>Withdrawn, Damaged, Not for loan, Restricted, Lost: yes or no</li>
            <li>Replacement cost</li>
            <li>Added on, Last seen on: YYYY-MM-DD</li>
          </Columns>
          {canCopies
            ? <MoveLoad orgId={orgId} kind="copies" />
            : <p className="text-sm text-archive">Loading copies takes the permission to add records.</p>}
        </li>
        <li className={step}>
          <h2 className="text-lg font-medium text-ink">4. Open loans</h2>
          <p className="text-sm text-ink">
            A CSV file of the loans still out. A Koha checkouts export loads as it is. Each loan follows your{' '}
            <Link to={`${base}/circulation-rules`} className={linkClass}>circulation rules</Link>, but not the
            patron&rsquo;s blocks and limits, as it was made already.
          </p>
          <Columns needs="Card number, Barcode, Lent on and Due. Dates are YYYY-MM-DD, with a time or not; a due date alone is due at 23:59">
            <li>Renewals, Last renewed</li>
          </Columns>
          {canLoans
            ? <MoveLoad orgId={orgId} kind="loans" />
            : <p className="text-sm text-archive">Loading loans takes the permission to set circulation policies.</p>}
        </li>
        <li className={step}>
          <h2 className="text-lg font-medium text-ink">5. Past loans (if you want them)</h2>
          <p className="text-sm text-ink">
            So that the <Link to={`${base}/loans/statistics`} className={linkClass}>circulation statistics</Link> and
            reports reach back before the move: a CSV file of the loans that had ended. A Koha old-issues export loads
            as it is. They don&rsquo;t say who borrowed: a card number is used to count that patron once, and
            isn&rsquo;t kept.
          </p>
          <Columns needs="Barcode, Lent on and Returned on. Dates are YYYY-MM-DD, with a time or not">
            <li>Due, Card number, Renewals</li>
            <li>Category: its name or code here</li>
          </Columns>
          {canLoans
            ? <MoveLoad orgId={orgId} kind="history" />
            : <p className="text-sm text-archive">Loading loans takes the permission to set circulation policies.</p>}
        </li>
      </ol>
    </div>
  );
}
