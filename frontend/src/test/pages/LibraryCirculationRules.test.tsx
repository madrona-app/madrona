import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import LibraryCirculationRulesPage from '../../pages/library/LibraryCirculationRulesPage';
import * as libraryApi from '../../lib/api/library';
import * as usePermissionsHook from '../../hooks/usePermissions';
import { checkA11y } from '../a11y';
import { lendsFor, policyTerms, ruleLabel } from '../../components/library/circulationText';
import { finePolicySummary, lostOnForPatron, lostOnText, lostPolicySummary } from '../../components/library/fineText';
import type { LibraryCirculationRule, LibraryFinePolicy, LibraryLoanPolicy } from '../../lib/api/library';

vi.mock('../../hooks/usePermissions', () => ({ usePermissions: vi.fn() }));
vi.mock('../../lib/api/library', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../lib/api/library')>();
  return {
    ...actual,
    getLoanPolicies: vi.fn(),
    createLoanPolicy: vi.fn(),
    updateLoanPolicy: vi.fn(),
    deleteLoanPolicy: vi.fn(),
    getCirculationRules: vi.fn(),
    createCirculationRule: vi.fn(),
    updateCirculationRule: vi.fn(),
    deleteCirculationRule: vi.fn(),
    matchCirculationRule: vi.fn(),
    getShelvingLocations: vi.fn(),
    getLibraryTypes: vi.fn(),
    getFinePolicies: vi.fn(),
    createFinePolicy: vi.fn(),
    updateFinePolicy: vi.fn(),
    deleteFinePolicy: vi.fn(),
  };
});

const lib = vi.mocked(libraryApi);
const perms = vi.mocked(usePermissionsHook.usePermissions);

function grant(keys: string[] | 'all') {
  perms.mockReturnValue({
    hasPermission: vi.fn((k: string) => keys === 'all' || keys.includes(k)),
    hasAnyPermission: vi.fn().mockReturnValue(true),
    hasAllPermissions: vi.fn().mockReturnValue(true),
  } as never);
}

const policy = (id: string, name: string, extra: Partial<LibraryLoanPolicy> = {}): LibraryLoanPolicy => ({
  loan_policy_id: id, name, description: null, loanable: true, loan_period: 3, loan_period_unit: 'weeks',
  max_renewals: 2, max_loans: null, closed_day_due: 'next_open_day', holds_allowed: true, fine_policy: null, rule_count: 1,
  created_at: null, updated_at: null, ...extra,
});
const STANDARD = policy('p1', 'Standard', { description: 'Most books', fine_policy: { id: 'f1', name: 'Daily' } });
const DAILY: LibraryFinePolicy = {
  fine_policy_id: 'f1', name: 'Daily', description: 'Adult books', overdue_fine: '0.25', overdue_fine_unit: 'day',
  grace_period: 2, max_overdue_fine: '5.00', count_closed_days: false, charge_replacement_cost: true, lost_item_fee: null,
  lost_processing_fee: null, refund_lost_fee: true, refund_processing_fee: false, lost_refund_days: null,
  lost_after_days: null, loan_policy_count: 1, created_at: null, updated_at: null,
};
const READING = policy('p2', 'Reading room only', { loanable: false, loan_period: null, loan_period_unit: null, max_renewals: 0, rule_count: 0 });

const rule = (id: string, extra: Partial<LibraryCirculationRule> = {}): LibraryCirculationRule => ({
  rule_id: id, location: null, patron_category: null, loan_type: null, material_type: null,
  loan_policy: { id: 'p1', name: 'Standard' }, notes: null, created_at: null, updated_at: null, ...extra,
});
const STAFF_MAIN = rule('r1', { location: { id: 'l1', name: 'Main' }, patron_category: { id: 'c1', name: 'Staff' } });
const SHORT = rule('r2', { loan_type: { id: 't2', name: 'Short loan' }, loan_policy: { id: 'p2', name: 'Reading room only' }, notes: 'Desk only' });

function renderPage() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={['/organizations/org-1/library/circulation-rules']}>
        <Routes>
          <Route path="/organizations/:orgId/library/circulation-rules" element={<LibraryCirculationRulesPage />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

const type = (id: string, name: string) => ({ id, name, code: null, description: null, is_active: true, sort_order: 0 }) as never;

beforeEach(() => {
  vi.clearAllMocks();
  grant('all');
  lib.getLoanPolicies.mockResolvedValue({ items: [READING, STANDARD] });
  lib.getCirculationRules.mockResolvedValue({ items: [STAFF_MAIN, SHORT] });
  lib.getFinePolicies.mockResolvedValue({ items: [DAILY], currency: 'GBP' });
  lib.getShelvingLocations.mockResolvedValue({ items: [{ location_id: 'l1', path: 'Main' }, { location_id: 'l2', path: 'Main, Stacks' }] as never, total: 2 });
  lib.getLibraryTypes.mockImplementation(async (_org, kind) => ({
    items: kind === 'patron-categories' ? [type('c1', 'Staff')] : kind === 'loan-types' ? [type('t1', 'Standard'), type('t2', 'Short loan')] : [type('m1', 'Book')],
    total: 1,
  }));
});

describe('circulation words', () => {
  it('say how a policy lends and what a rule names', () => {
    expect(lendsFor(STANDARD)).toBe('3 weeks');
    expect(lendsFor({ ...STANDARD, loan_period: 1, loan_period_unit: 'hours' })).toBe('1 hour');
    expect(lendsFor(READING)).toBe('Library use only');
    expect(policyTerms(STANDARD)).toBe('Renewable 2 times; no limit on how many');
    expect(policyTerms({ ...STANDARD, max_renewals: 1, max_loans: 10 })).toBe('Renewable once; up to 10 at once');
    expect(policyTerms({ ...STANDARD, max_renewals: 0 })).toBe('Not renewable; no limit on how many');
    expect(policyTerms({ ...STANDARD, closed_day_due: 'previous_open_day' })).toBe(
      'Renewable 2 times; no limit on how many; open day before',
    );
    expect(policyTerms({ ...STANDARD, closed_day_due: 'keep' })).toMatch(/; kept on closed days$/);
    expect(policyTerms(READING)).toMatch(/used in the reading room, not borrowed/);
    expect(ruleLabel(STAFF_MAIN)).toBe('Main · Staff');
    expect(ruleLabel(rule('r9'))).toBe('Everything');
  });
});

describe('LibraryCirculationRulesPage', () => {
  it('shows the policies and the rules, strongest first, and what no rule covers', async () => {
    const { container } = renderPage();
    const policies = await within(await screen.findByRole('region', { name: 'Loan policies' })).findByRole('table');
    const standard = within(policies).getByRole('rowheader', { name: /Standard/ }).closest('tr')!;
    expect(standard).toHaveTextContent('StandardMost books3 weeksRenewable 2 times; no limit on how manyFines: Daily1');
    expect(within(policies).getByRole('rowheader', { name: /Reading room only/ }).closest('tr')).toHaveTextContent('Library use only');
    const rules = await within(screen.getByRole('region', { name: 'Rules' })).findByRole('table');
    const rows = within(rules).getAllByRole('row').slice(1);
    expect(rows[0]).toHaveTextContent('MainStaffAnyAnyStandard');
    expect(rows[1]).toHaveTextContent('AnyAnyShort loanAnyReading room onlyDesk only');
    expect(screen.getByText(/Anything no rule covers is for use in the library only/)).toBeInTheDocument();
    expect((await checkA11y(container)).violations).toEqual([]);
  });

  it('adds a policy that lends, and one that does not', async () => {
    lib.createLoanPolicy.mockResolvedValue(policy('p3', 'Short loan'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a policy' }));
    const form = screen.getByRole('form', { name: 'Add a loan policy' });
    fireEvent.click(within(form).getByRole('button', { name: 'Save policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Give the policy a name.');
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: ' Short loan ' } });
    fireEvent.change(within(form).getByLabelText('Lends for'), { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('from 1 to 1000');
    fireEvent.change(within(form).getByLabelText('Lends for'), { target: { value: '4' } });
    fireEvent.change(within(form).getByLabelText('Unit'), { target: { value: 'hours' } });
    fireEvent.change(within(form).getByLabelText('At most at once'), { target: { value: '2' } });
    const closed = within(form).getByLabelText('If due on a day the library is closed');
    expect(closed).toHaveValue('next_open_day');
    fireEvent.change(closed, { target: { value: 'previous_open_day' } });
    const holds = within(form).getByLabelText('Patrons may place holds');
    expect(holds).toBeChecked();
    expect(holds).toHaveAccessibleDescription(/to borrow the next one back/);
    fireEvent.click(holds);
    fireEvent.click(within(form).getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(lib.createLoanPolicy).toHaveBeenCalledWith('org-1', {
      name: 'Short loan', description: null, loanable: true, loan_period: 4, loan_period_unit: 'hours', max_renewals: 0, max_loans: 2,
      closed_day_due: 'previous_open_day', holds_allowed: false, fine_policy_id: null,
    }));
    expect(await screen.findByText('Saved the policy Short loan.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Add a policy' }));
    const again = screen.getByRole('form', { name: 'Add a loan policy' });
    fireEvent.change(within(again).getByLabelText('Name'), { target: { value: 'Closed stacks' } });
    fireEvent.click(within(again).getByLabelText(/Copies can be borrowed/));
    expect(within(again).queryByLabelText('Lends for')).not.toBeInTheDocument();
    fireEvent.click(within(again).getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(lib.createLoanPolicy).toHaveBeenLastCalledWith('org-1', {
      name: 'Closed stacks', description: null, loanable: false, loan_period: null, loan_period_unit: null, max_renewals: 0, max_loans: null,
      fine_policy_id: null,
    }));
  });

  it('lists fine policies and says what each fines', async () => {
    expect(finePolicySummary(DAILY, 'GBP')).toBe('£0.25 a day; none if back within 2 days; at most £5.00 a loan; closed days not counted');
    expect(finePolicySummary({ ...DAILY, overdue_fine_unit: 'hour', grace_period: 0, max_overdue_fine: null, count_closed_days: true }, 'USD'))
      .toBe('$0.25 an hour; closed days counted');
    renderPage();
    const fines = await within(await screen.findByRole('region', { name: 'Fine policies' })).findByRole('table');
    const daily = within(fines).getByRole('rowheader', { name: /Daily/ }).closest('tr')!;
    expect(daily).toHaveTextContent(
      'DailyAdult books£0.25 a day; none if back within 2 days; at most £5.00 a loan; closed days not counted'
      + 'Lost: the replacement cost; the charge for the copy refunded whenever it comes back1',
    );
    expect(screen.getByRole('region', { name: 'Fine policies' })).toHaveTextContent('in GBP');
  });

  it('says what a policy charges for lost copies', () => {
    const lost = { ...DAILY, overdue_fine: null };
    expect(finePolicySummary(lost, 'USD')).toBe('No fine for being late');
    expect(lostPolicySummary({ ...lost, lost_item_fee: '20.00', lost_processing_fee: '5.00', lost_refund_days: 30 }, 'USD'))
      .toBe('Lost: the replacement cost, else $20.00 and $5.00 processing; the charge for the copy refunded if it comes back within 30 days');
    expect(lostPolicySummary({ ...lost, charge_replacement_cost: false, lost_item_fee: '15.00', refund_lost_fee: false }, 'USD'))
      .toBe('Lost: $15.00; nothing refunded if it comes back');
    expect(lostPolicySummary({ ...lost, charge_replacement_cost: false, lost_processing_fee: '2.00', refund_processing_fee: true }, 'USD'))
      .toBe('Lost: $2.00 processing; the processing fee refunded whenever it comes back');
    expect(lostPolicySummary({ ...lost, charge_replacement_cost: false }, 'USD')).toBe('Lost: nothing charged');
    expect(lostPolicySummary({ ...lost, lost_after_days: 60 }, 'USD'))
      .toBe('Lost: the replacement cost; the charge for the copy refunded whenever it comes back; counted as lost 60 days after the due day');
    expect(lostPolicySummary({ ...lost, charge_replacement_cost: false, lost_after_days: 1 }, 'USD'))
      .toBe('Lost: nothing charged; counted as lost 1 day after the due day');
  });

  it('says when a loan will be counted as lost, and once the day has come', () => {
    expect(lostOnText('2027-01-09', '2026-12-31')).toBe("Counted as lost on Jan 9, 2027 if it isn't back.");
    expect(lostOnText('2026-12-31', '2026-12-31')).toBe("Counted as lost within the hour if it isn't back.");
    expect(lostOnForPatron('2027-01-09', '2026-12-31')).toBe("If it isn't back before Jan 9, 2027, it will be counted as lost.");
    expect(lostOnForPatron('2026-12-30', '2026-12-31')).toBe('It is about to be counted as lost.');
  });

  it('counts loans as lost after so many days', async () => {
    lib.updateFinePolicy.mockResolvedValue({ ...DAILY, lost_after_days: 45 });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Change Daily' }));
    const form = screen.getByRole('form', { name: 'Change Daily' });
    const after = within(form).getByLabelText('Count as lost after (days)');
    expect(after).toHaveAccessibleDescription(/declared lost automatically and charged as below/);
    fireEvent.change(after, { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Count loans as lost after a whole number of days');
    fireEvent.change(after, { target: { value: '45' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    await waitFor(() => expect(lib.updateFinePolicy).toHaveBeenCalledWith('org-1', 'f1', expect.objectContaining({
      lost_after_days: 45,
    })));
  });

  it('adds a policy that only counts loans as lost', async () => {
    lib.createFinePolicy.mockResolvedValue({ ...DAILY, fine_policy_id: 'f4', name: 'Counted', overdue_fine: null });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a fine policy' }));
    const form = screen.getByRole('form', { name: 'Add a fine policy' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Counted' } });
    fireEvent.click(within(form).getByLabelText(/Charge a copy.s replacement cost/));
    fireEvent.change(within(form).getByLabelText('Count as lost after (days)'), { target: { value: '90' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    await waitFor(() => expect(lib.createFinePolicy).toHaveBeenCalledWith('org-1', expect.objectContaining({
      name: 'Counted', overdue_fine: null, charge_replacement_cost: false, lost_item_fee: null, lost_after_days: 90,
    })));
  });

  it('adds a policy for lost copies only, and not one that charges nothing', async () => {
    lib.createFinePolicy.mockResolvedValue({ ...DAILY, fine_policy_id: 'f3', name: 'Fine-free', overdue_fine: null });
    const { container } = renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a fine policy' }));
    const form = screen.getByRole('form', { name: 'Add a fine policy' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Fine-free' } });
    expect(within(form).getByLabelText('Fine (GBP)')).toHaveAccessibleDescription('Empty: never fined for being late.');
    fireEvent.click(within(form).getByLabelText(/Charge a copy.s replacement cost/));
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('This policy would do nothing');
    expect(within(form).getByLabelText('Charge for a lost copy (GBP)')).toBeInTheDocument();
    fireEvent.click(within(form).getByLabelText(/Charge a copy.s replacement cost/));
    fireEvent.change(within(form).getByLabelText('Charge for a copy without one (GBP)'), { target: { value: '20' } });
    fireEvent.change(within(form).getByLabelText('Processing fee (GBP)'), { target: { value: 'five' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the processing fee as an amount');
    fireEvent.change(within(form).getByLabelText('Processing fee (GBP)'), { target: { value: '5' } });
    fireEvent.change(within(form).getByLabelText('Refund if back within (days)'), { target: { value: '0' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Refund within a whole number of days');
    fireEvent.change(within(form).getByLabelText('Refund if back within (days)'), { target: { value: '30' } });
    fireEvent.click(within(form).getByLabelText('Refund the processing fee too'));
    expect((await checkA11y(container)).violations).toEqual([]);
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    await waitFor(() => expect(lib.createFinePolicy).toHaveBeenCalledWith('org-1', expect.objectContaining({
      name: 'Fine-free', overdue_fine: null, charge_replacement_cost: true, lost_item_fee: '20.00',
      lost_processing_fee: '5.00', refund_lost_fee: true, refund_processing_fee: true, lost_refund_days: 30,
    })));
  });

  it('adds a fine policy, checking the money, and names it on a loan policy', async () => {
    lib.createFinePolicy.mockResolvedValue({ ...DAILY, fine_policy_id: 'f2', name: 'Hourly' });
    lib.updateLoanPolicy.mockResolvedValue(STANDARD);
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a fine policy' }));
    const form = screen.getByRole('form', { name: 'Add a fine policy' });
    fireEvent.change(within(form).getByLabelText('Name'), { target: { value: 'Hourly' } });
    fireEvent.change(within(form).getByLabelText('Fine (GBP)'), { target: { value: '0.255' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Enter the fine as an amount in GBP');
    fireEvent.change(within(form).getByLabelText('Fine (GBP)'), { target: { value: '£0.5' } });
    fireEvent.change(within(form).getByLabelText('For each'), { target: { value: 'hour' } });
    expect(within(form).getByLabelText('Grace (hours)')).toHaveAccessibleDescription(/Back within it: no fine/);
    fireEvent.change(within(form).getByLabelText('Grace (hours)'), { target: { value: '1' } });
    fireEvent.change(within(form).getByLabelText('At most a loan (GBP)'), { target: { value: '10' } });
    fireEvent.click(within(form).getByLabelText(/Count days the library is closed/));
    fireEvent.click(within(form).getByRole('button', { name: 'Save fine policy' }));
    await waitFor(() => expect(lib.createFinePolicy).toHaveBeenCalledWith('org-1', {
      name: 'Hourly', description: null, overdue_fine: '0.50', overdue_fine_unit: 'hour', grace_period: 1,
      max_overdue_fine: '10.00', count_closed_days: true, charge_replacement_cost: true, lost_item_fee: null,
      lost_processing_fee: null, refund_lost_fee: true, refund_processing_fee: false, lost_refund_days: null,
      lost_after_days: null,
    }));
    expect(await screen.findByText('Saved the fine policy Hourly.')).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Change Standard' }));
    const loanForm = screen.getByRole('form', { name: 'Change Standard' });
    const fines = within(loanForm).getByLabelText('Fines and fees');
    expect(fines).toHaveValue('f1');
    fireEvent.change(fines, { target: { value: '' } });
    fireEvent.click(within(loanForm).getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(lib.updateLoanPolicy).toHaveBeenCalledWith('org-1', 'p1', expect.objectContaining({ fine_policy_id: null })));
  });

  it('changes a policy and says why one could not be deleted', async () => {
    lib.updateLoanPolicy.mockResolvedValue({ ...STANDARD, loan_period: 4 });
    lib.deleteLoanPolicy.mockRejectedValue(new Error('Standard cannot be deleted: 1 circulation rule chooses it. Change them first.'));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Change Standard' }));
    const form = screen.getByRole('form', { name: 'Change Standard' });
    expect(within(form).getByLabelText('Lends for')).toHaveValue(3);
    expect(within(form).getByLabelText('Renewals')).toHaveValue(2);
    fireEvent.change(within(form).getByLabelText('Lends for'), { target: { value: '4' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save policy' }));
    await waitFor(() => expect(lib.updateLoanPolicy).toHaveBeenCalledWith('org-1', 'p1', expect.objectContaining({ loan_period: 4, max_renewals: 2 })));

    fireEvent.click(screen.getByRole('button', { name: 'Delete Standard' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Delete Standard?' })).getByRole('button', { name: 'Delete' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('1 circulation rule chooses it');
  });

  it('adds a rule from the lists, any for what it leaves empty', async () => {
    lib.createCirculationRule.mockResolvedValue(rule('r3', { location: { id: 'l2', name: 'Main, Stacks' } }));
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Add a rule' }));
    const form = await screen.findByRole('form', { name: 'Add a rule' });
    fireEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    expect(await within(form).findByRole('alert')).toHaveTextContent('Choose the loan policy');
    expect(within(form).getByLabelText('Shelving location')).toHaveAccessibleDescription(/locations below it/);
    fireEvent.change(within(form).getByLabelText('Shelving location'), { target: { value: 'l2' } });
    fireEvent.change(within(form).getByLabelText('Loan policy'), { target: { value: 'p1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    await waitFor(() => expect(lib.createCirculationRule).toHaveBeenCalledWith('org-1', {
      location_id: 'l2', patron_category_id: null, loan_type_id: null, material_type_id: null, loan_policy_id: 'p1', notes: null,
    }));
    expect(await screen.findByText('Saved the rule for main, stacks.')).toBeInTheDocument();
  });

  it('changes and deletes a rule', async () => {
    lib.updateCirculationRule.mockResolvedValue(STAFF_MAIN);
    lib.deleteCirculationRule.mockResolvedValue({ message: 'Circulation rule deleted' });
    renderPage();
    fireEvent.click(await screen.findByRole('button', { name: 'Change the rule for Main · Staff' }));
    const form = await screen.findByRole('form', { name: 'Change rule' });
    expect(within(form).getByLabelText('Patron category')).toHaveValue('c1');
    fireEvent.change(within(form).getByLabelText('Patron category'), { target: { value: '' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Save rule' }));
    await waitFor(() => expect(lib.updateCirculationRule).toHaveBeenCalledWith('org-1', 'r1', expect.objectContaining({ patron_category_id: null, location_id: 'l1' })));
    fireEvent.click(screen.getByRole('button', { name: 'Delete the rule for Short loan' }));
    fireEvent.click(within(await screen.findByRole('dialog', { name: 'Delete this rule?' })).getByRole('button', { name: 'Delete' }));
    await waitFor(() => expect(lib.deleteCirculationRule).toHaveBeenCalledWith('org-1', 'r2'));
  });

  it('says which rule applies to a copy for a patron', async () => {
    lib.matchCirculationRule.mockResolvedValueOnce({
      item_id: 'i1', barcode: 'C-1', title: 'Field guide', patron_id: 'pa', patron_name: 'Okafor, Ada',
      location: { id: 'l1', name: 'Main' }, patron_category: { id: 'c1', name: 'Staff' }, loan_type: { id: 't1', name: 'Standard' },
      material_type: null, rule: STAFF_MAIN, loan_policy: STANDARD, loanable: true, reason: null,
      due_at: '2026-12-21T23:59:00-05:00', also_matched: [STAFF_MAIN, rule('r9')],
    });
    lib.matchCirculationRule.mockResolvedValueOnce({
      item_id: 'i2', barcode: 'C-2', title: 'Field guide', patron_id: null, patron_name: null, location: null,
      patron_category: null, loan_type: null, material_type: null, rule: null, loan_policy: null, loanable: false,
      reason: 'No circulation rule covers this copy, so it is for use in the library only.', due_at: null, also_matched: [],
    });
    renderPage();
    const form = await screen.findByRole('form', { name: 'Which rule applies' });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: ' C-1 ' } });
    fireEvent.change(within(form).getByLabelText('Card number (optional)'), { target: { value: 'P-1' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check' }));
    await waitFor(() => expect(lib.matchCirculationRule).toHaveBeenCalledWith('org-1', { barcode: 'C-1', card_number: 'P-1' }));
    expect(await screen.findByText(/Lent under/)).toHaveTextContent('Lent under Standard for 3 weeks: a loan made now is due');
    expect(screen.getByText('By the rule for Main · Staff.')).toBeInTheDocument();
    expect(screen.getByText(/Also matched, weaker: Everything \(Standard\)/)).toBeInTheDocument();
    fireEvent.change(within(form).getByLabelText('Card number (optional)'), { target: { value: '' } });
    fireEvent.change(within(form).getByLabelText('Barcode'), { target: { value: 'C-2' } });
    fireEvent.click(within(form).getByRole('button', { name: 'Check' }));
    expect(await screen.findByText(/Not lent\. No circulation rule covers this copy/)).toBeInTheDocument();
    expect(screen.getByText(/for a patron in no category/)).toBeInTheDocument();
  });

  it('shows the rules, without changing them, to someone who may only look', async () => {
    grant(['library.circulation.view']);
    renderPage();
    await screen.findByRole('region', { name: 'Rules' });
    await within(screen.getByRole('region', { name: 'Rules' })).findByRole('table');
    expect(screen.queryByRole('button', { name: /Add|Change|Delete/ })).not.toBeInTheDocument();
    expect(lib.getShelvingLocations).not.toHaveBeenCalled();
  });
});
