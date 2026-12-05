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
import { Link, useParams } from 'react-router-dom';
import { Truck } from 'lucide-react';
import { usePermissions } from '../../hooks/usePermissions';
import MoveLoad from '../../components/library/MoveLoad';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';
const linkClass = `text-copper-dark hover:text-ink underline underline-offset-2 rounded ${focusRing}`;

export default function LibraryMovePage() {
  const { orgId } = useParams<{ orgId: string }>();
  const { hasPermission } = usePermissions();
  if (!orgId) return null;
  const base = `/organizations/${orgId}/library`;
  const canCopies = hasPermission('library.create');
  const canLoans = hasPermission('library.circulation.manage');

  return (
    <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-8">
      <div className="space-y-2">
        <h1 className="text-xl font-semibold text-ink flex items-center gap-2">
          <Truck size={22} aria-hidden="true" className="text-bark" />
          Move from another system
        </h1>
        <p className="text-sm text-archive">
          Bring the catalog, patrons, copies and loans from the system you use now, in this order. Each file is
          previewed before anything changes: if any line is wrong, nothing is loaded, and the preview says which lines
          to put right. Loading a file again leaves what is here already as it is, so you can rehearse with part of
          an export, and finish a load that was cut short. Set each preview&rsquo;s counts beside the old
          system&rsquo;s own.
        </p>
      </div>

      <ol className="space-y-8">
        <li className="space-y-2">
          <h2 className="text-lg font-semibold text-ink">1. Records</h2>
          <p className="text-sm text-ink">
            Export the catalog as MARC and <Link to={`${base}/import`} className={linkClass}>import the records</Link>,
            up to 5,000 records a file. Each record keeps the fields it came with, so the old system&rsquo;s record
            number (its 001, Koha&rsquo;s 999 $c, or a 035) finds it again when the copies load. Set up the{' '}
            <Link to={`${base}/locations`} className={linkClass}>shelving locations</Link> and{' '}
            <Link to={`${base}/types`} className={linkClass}>material and loan types</Link> first, with the old
            system&rsquo;s codes.
          </p>
        </li>
        <li className="space-y-2">
          <h2 className="text-lg font-semibold text-ink">2. Patrons</h2>
          <p className="text-sm text-ink">
            <Link to={`${base}/patrons/load`} className={linkClass}>Load the patrons</Link> from a CSV file, matched by
            card number.
          </p>
        </li>
        <li className="space-y-3">
          <h2 className="text-lg font-semibold text-ink">3. Copies</h2>
          <p className="text-sm text-ink">
            A CSV file of the old system&rsquo;s items, a line for each copy. <strong>Barcode</strong> (every copy needs
            one), and what finds its record: <strong>Record number</strong> (the old system&rsquo;s), ISBN, LCCN or
            OCLC number, the first that finds one record. Then, as you have them: Location (its code, name or path)
            and Branch (which of two locations with one name), Call number, Copy number, Enumeration, Chronology,
            Material type and Loan type (code or name), Status (available, in processing, missing or lost), Withdrawn,
            Damaged, Not for loan, Restricted, Lost (yes or no), Replacement cost, Added on and Last seen on
            (YYYY-MM-DD), Condition. A Koha items export loads as it is. Each copy goes into its record&rsquo;s holding
            at its location, or a new one. A copy on loan loads as available: step 4 lends it.
          </p>
          {canCopies
            ? <MoveLoad orgId={orgId} kind="copies" />
            : <p className="text-sm text-archive">Loading copies takes the permission to add records.</p>}
        </li>
        <li className="space-y-3">
          <h2 className="text-lg font-semibold text-ink">4. Open loans</h2>
          <p className="text-sm text-ink">
            A CSV file of the loans still out: <strong>Card number</strong>, <strong>Barcode</strong>,{' '}
            <strong>Lent on</strong> and <strong>Due</strong> (YYYY-MM-DD, with a time or not; a due date alone is due
            at 23:59), then Renewals and Last renewed. A Koha checkouts export loads as it is. Each loan takes the
            policy your <Link to={`${base}/circulation-rules`} className={linkClass}>circulation rules</Link> give,
            as at the desk; the patron&rsquo;s blocks and limits aren&rsquo;t checked, as these loans exist already.
          </p>
          {canLoans
            ? <MoveLoad orgId={orgId} kind="loans" />
            : <p className="text-sm text-archive">Loading loans takes the permission to set circulation policies.</p>}
        </li>
        <li className="space-y-3">
          <h2 className="text-lg font-semibold text-ink">5. Past loans (if you want them)</h2>
          <p className="text-sm text-ink">
            So that the <Link to={`${base}/loans/statistics`} className={linkClass}>circulation statistics</Link> and
            reports reach back before the move: a CSV file of the loans that had ended. <strong>Barcode</strong>,{' '}
            <strong>Lent on</strong> and <strong>Returned on</strong> (YYYY-MM-DD, with a time or not), then Due, Card
            number, Category (its name or code here) and Renewals. A Koha old-issues export loads as it is. They come
            in without their patrons, as loans that have ended here stop naming them: a card number is used only to
            count that patron once with their later loans, and for their category, and isn&rsquo;t kept. Loans of
            copies not brought here are skipped, and the preview lists them.
          </p>
          {canLoans
            ? <MoveLoad orgId={orgId} kind="history" />
            : <p className="text-sm text-archive">Loading loans takes the permission to set circulation policies.</p>}
        </li>
      </ol>
    </div>
  );
}
