import { describe, it, expect } from 'vitest';
import { csvParts } from '../../../components/library/csvParts';

describe('csvParts', () => {
  it('cuts the rows into parts, each with the header, saying where each starts', () => {
    const text = 'Barcode,ISBN\nA-1,1\nA-2,2\nA-3,3\nA-4,4\nA-5,5\n';
    expect(csvParts(text, 2)).toEqual([
      { text: 'Barcode,ISBN\nA-1,1\nA-2,2\n', rows: 2, firstLine: 2 },
      { text: 'Barcode,ISBN\nA-3,3\nA-4,4\n', rows: 2, firstLine: 4 },
      { text: 'Barcode,ISBN\nA-5,5\n', rows: 1, firstLine: 6 },
    ]);
  });

  it('keeps a quoted cell whole, line breaks and quotes in it, and counts its lines', () => {
    const text = '\ufeffBarcode,Condition\r\nA-1,"Torn,\r\nsee the ""note"""\r\n\r\nA-2,Good\r\nA-3,Fine';
    const parts = csvParts(text, 2);
    expect(parts.map((p) => p.rows)).toEqual([2, 1]);
    expect(parts[0].text).toBe('Barcode,Condition\nA-1,"Torn,\r\nsee the ""note"""\nA-2,Good\n');
    // The quoted cell runs over lines 2 and 3, line 4 is empty, A-2 is line 5: A-3 starts on line 6.
    expect(parts[1]).toEqual({ text: 'Barcode,Condition\nA-3,Fine\n', rows: 1, firstLine: 6 });
  });

  it('nothing to cut', () => {
    expect(csvParts('', 10)).toEqual([]);
    expect(csvParts('Barcode,ISBN\n', 10)).toEqual([]);
  });
});
