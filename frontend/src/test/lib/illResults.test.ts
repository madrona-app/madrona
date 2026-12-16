import { describe, it, expect } from 'vitest';
import type { IllHolding, IllTitle } from '../../lib/api/ill';
import { count, holdingsOf, isLeft, isUnchecked, NO_FILTERS, sorted, withChecked } from '../../components/ill/illResults';
import { configOf, formOf, NEW_CONFIG, REDACTED, withSystem } from '../../components/ill/librarySystems';
import { libraryFieldsOf, libraryFormOf, libraryProblem } from '../../components/ill/illEntry';

const holding = (library: string, extra: Partial<IllHolding> = {}): IllHolding => ({
  library_id: library, library, code: library, connection_id: 'c', record_id: '1', call_number: null, location: null,
  copies: 1, available: 1, status: 'available', due: null, checked: true, as_of: null, ...extra,
});
const title = (name: string, extra: Partial<IllTitle> = {}): IllTitle => ({
  key: name, title: name, subtitle: null, author: 'Austen, Jane', format: 'book', format_label: 'Book', year: 1999,
  first_year: 1990, edition: null, publisher: null, language: null, isbns: [], lccn: null, oclc: null, summary: null,
  subjects: [], holdings: [holding('Maple')], libraries: 1, available_at: 1, ...extra,
});

describe('narrowing what a search found', () => {
  const emma = title('Emma', { holdings: [holding('Maple'), holding('Oak', { status: 'out' })], subjects: ['England'] });
  it.each([
    [{ available: true, libraries: ['Oak'] }, false],
    [{ available: true, libraries: ['Maple'] }, true],
    [{ formats: ['DVD'] }, false],
    [{ authors: ['Austen, Jane'] }, true],
    [{ authors: ['No author given'] }, false],
    [{ subjects: ['France', 'England'] }, true],
    [{ subjects: ['France'] }, false],
    [{ from: '1995' }, true],
    [{ from: '2000' }, false],
    [{ to: '1989' }, false],
    [{ to: '1995' }, true],
    [{ from: 'x', to: '' }, true],
    [{ words: 'emma àusten' }, true],
    [{ words: 'emma dickens' }, false],
  ])('%j', (filters, left) => {
    expect(isLeft(emma, { ...NO_FILTERS, ...filters })).toBe(left);
  });

  it('counts a filter’s own choices without it', () => {
    const filters = { ...NO_FILTERS, formats: ['DVD'] };
    expect(isLeft(emma, filters, 'formats')).toBe(true);
    expect(holdingsOf(emma, { ...NO_FILTERS, available: true }).map((h) => h.library)).toEqual(['Maple']);
    expect(count([emma, title('B')], (t) => t.holdings.map((h) => h.library))).toEqual([
      { value: 'Maple', count: 2 }, { value: 'Oak', count: 1 },
    ]);
  });

  it('says what is in now, where it wasn’t known', () => {
    const t = title('Emma', { holdings: [
      holding('Maple', { status: 'unknown', checked: false }), holding('Oak', { status: 'unknown', checked: false }),
      holding('Pine', { status: 'out' }), holding('Elm', { status: 'not_lent', checked: false }),
    ] });
    expect(t.holdings.map(isUnchecked)).toEqual([true, true, false, false]);
    // Nothing could be asked.
    expect(withChecked(t, undefined)).toBe(t);
    expect(withChecked(t, t.holdings.filter((h) => !h.checked))).toBe(t);
    const now = withChecked(t, [holding('Oak'), holding('Pine'), holding('Maple', { status: 'unknown', checked: false })]);
    expect(now.holdings.map((h) => [h.library, h.status, h.checked])).toEqual([
      ['Oak', 'available', true], ['Maple', 'unknown', false], ['Pine', 'out', true], ['Elm', 'not_lent', false],
    ]);
    expect(now.available_at).toBe(1);
  });

  it('is put in order', () => {
    const all = [title('The zoo', { year: 2001, libraries: 3 }), title('A bee', { year: null, author: null }), title('Cat')];
    const order = (s: Parameters<typeof sorted>[1]) => sorted(all, s).map((t) => t.title);
    expect(order('best')).toEqual(['The zoo', 'A bee', 'Cat']);
    expect(order('title')).toEqual(['A bee', 'Cat', 'The zoo']);
    expect(order('author')).toEqual(['The zoo', 'Cat', 'A bee']);
    expect(order('newest')).toEqual(['The zoo', 'Cat', 'A bee']);
    expect(order('most')[0]).toBe('The zoo');
  });
});

describe('a library system’s settings', () => {
  it('fill in what the system is usually like, over what wasn’t typed', () => {
    const sierra = withSystem(NEW_CONFIG, 'sierra');
    expect(sierra).toMatchObject({ database: 'innopac', record_syntax: 'opac', copies: 'opac', port: '210' });
    expect(withSystem({ ...sierra, port: '9999', database: 'mine' }, 'alma')).toMatchObject({
      port: '9999', database: 'mine', copies: 'alma', record_syntax: 'usmarc',
    });
  });

  it('are saved whole, so what is cleared is cleared', () => {
    const form = formOf({ system: 'koha', host: 'h', port: 210, database: 'd', user: 'me', password: REDACTED, copies: 'custom',
      copy_fields: { tag: '949', library: 'l', available_when: ['In'] } });
    expect(form.password).toBe('');
    const all = (change: 'keep' | 'set' | 'clear') => ({ password: change, sip_password: change, harvest_password: change });
    expect(configOf({ ...form, user: ' ' }, all('keep'))).toMatchObject({
      port: 210, user: null, password: REDACTED, seconds: 10, at_once: 4,
      copy_fields: { tag: '949', library: 'l', status: null, available_when: ['In'] },
    });
    expect(configOf({ ...form, password: 'new', copies: 'opac' }, all('set'))).toMatchObject({
      password: 'new', copy_fields: null, record_syntax: 'opac',
    });
    expect(configOf({ ...form, port: '2x' }, all('clear'))).toMatchObject({ port: 0, password: null });
    // What isn’t used isn’t kept.
    const copied = { ...form, harvest: 'oai' as const, harvest_url: ' https://maple.example.org/oai ', harvest_set: 'all' };
    expect(configOf(copied, all('keep'))).toMatchObject({
      harvest: 'oai', harvest_url: 'https://maple.example.org/oai', harvest_set: 'all', harvest_password: REDACTED,
    });
    expect(configOf({ ...copied, harvest: 'url' }, all('keep'))).toMatchObject({ harvest_set: null, harvest_password: REDACTED });
    expect(configOf({ ...copied, harvest: 'upload' }, all('keep'))).toMatchObject({ harvest: 'upload', harvest_url: null, harvest_password: null });
  });
});

describe('a library’s entry', () => {
  it('is checked before it is sent', () => {
    const form = { ...libraryFormOf(), name: 'Maple', code: 'MAPLE' };
    expect(libraryProblem(libraryFormOf())).toMatch(/name and its code/);
    expect(libraryProblem({ ...form, loan_days: '0' })).toMatch(/1 to 365/);
    expect(libraryProblem({ ...form, loan_days: '28', max_renewals: '0' })).toBe('');
    expect(libraryProblem({ ...form, reader_limit: '1.5' })).toBe('Things each can ask for at once: give a number from 1 to 100, or leave it empty.');
  });

  it('leaves its own manager what is the library’s to say', () => {
    const form = { ...libraryFormOf(), name: 'Maple', code: 'MAPLE', email: ' ', loan_days: '28', max_renewals: '0', branch_codes: 'A, B,' };
    expect(libraryFieldsOf(form, true)).toMatchObject({ name: 'Maple', email: null, loan_days: 28, max_renewals: 0, lend_at_once: null, branch_codes: ['A', 'B'], connector_instance_id: null });
    expect(libraryFieldsOf(form, false)).not.toHaveProperty('name');
    expect(libraryFieldsOf(form, false)).not.toHaveProperty('is_active');
  });
});
