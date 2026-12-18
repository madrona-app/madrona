import { describe, it, expect } from 'vitest';
import { SUPPORTED_LOCALES } from '../../lib/i18n/locales';
import { getVisitStrings } from '../../lib/i18n/visitStrings';
import { getYourDataStrings } from '../../lib/i18n/yourDataStrings';

describe('your-data strings', () => {
  it.each(SUPPORTED_LOCALES)('%s names the museum, the months, and differs from English', (locale) => {
    const strings = getYourDataStrings(locale);
    expect(strings.title('Harbour Museum')).toContain('Harbour Museum');
    expect(strings.howLong(18)).toContain('18');
    if (locale !== 'en') {
      expect(strings.seenByStaff).not.toBe(getYourDataStrings('en').seenByStaff);
      expect(getVisitStrings(locale).yourData).not.toBe(getVisitStrings('en').yourData);
    }
  });

  it('falls back to English', () => {
    expect(getYourDataStrings('xx')).toBe(getYourDataStrings('en'));
  });
});
