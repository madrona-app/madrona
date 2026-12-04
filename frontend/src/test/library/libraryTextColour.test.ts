import { readFileSync, readdirSync, statSync } from 'fs';
import { join } from 'path';

import { describe, it, expect } from 'vitest';

/**
 * Library text is set in a colour that meets WCAG 1.4.3 (4.5:1) wherever it
 * sits: copper-dark, not bark.
 *
 * Bark (#B0533A), the terracotta accent, is 4.33:1 on the app's page
 * background, so axe failed Library links and buttons drawn on it. It stays
 * the colour of icons and borders, which need 3:1. These guard both halves:
 * the colours' contrast, read from the theme, and Library sources not
 * setting text in bark again.
 */

const SRC = join(__dirname, '../..');
const CSS = readFileSync(join(SRC, 'index.css'), 'utf8');

function token(name: string): [number, number, number] {
  const found = CSS.match(new RegExp(`--color-${name}:\\s*(\\d+)\\s+(\\d+)\\s+(\\d+)`));
  if (!found) throw new Error(`No --color-${name} in index.css`);
  return [Number(found[1]), Number(found[2]), Number(found[3])];
}

function luminance([r, g, b]: [number, number, number]): number {
  const f = (c: number) => {
    const v = c / 255;
    return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
}

function contrast(a: [number, number, number], b: [number, number, number]): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi + 0.05) / (lo + 0.05);
}

// The page background: parchment 78%, stone 22% (--app-canvas).
function canvas(): [number, number, number] {
  const p = token('parchment');
  const s = token('stone');
  return [0, 1, 2].map((i) => Math.round(s[i] * 0.22 + p[i] * 0.78)) as [number, number, number];
}

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const path = join(dir, f);
    return statSync(path).isDirectory() ? files(path) : /\.tsx?$/.test(f) ? [path] : [];
  });
}

describe('Library text colour', () => {
  it('copper-dark meets 4.5:1 on the page background and on cards; bark does not', () => {
    for (const ground of [canvas(), token('parchment'), token('parchment-warm')]) {
      expect(contrast(token('copper-dark'), ground)).toBeGreaterThanOrEqual(4.5);
    }
    expect(contrast(token('bark'), canvas())).toBeLessThan(4.5);
  });

  it('Library sources set text in copper-dark, keeping bark for icons and borders', () => {
    const library = [
      ...files(join(SRC, 'pages/library')),
      ...files(join(SRC, 'components/library')),
      ...files(join(SRC, 'pages/discover/libraryPatron')),
      ...readdirSync(join(SRC, 'pages/discover')).filter((f) => /^Library.*\.tsx$/.test(f)).map((f) => join(SRC, 'pages/discover', f)),
    ];
    expect(library.length).toBeGreaterThan(50);
    const offending = library.flatMap((path) => readFileSync(path, 'utf8').split('\n').flatMap((line, i) => (
      // An icon (sized, or hidden from assistive technology) may be bark.
      /\btext-bark\b/.test(line) && !/size=\{|aria-hidden/.test(line) ? [`${path.slice(SRC.length + 1)}:${i + 1}`] : []
    )));
    expect(offending).toEqual([]);
  });
});
