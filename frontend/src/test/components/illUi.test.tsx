import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';
import { WideTable } from '../../components/bridge/illUi';

describe('a wide table', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('is reached with the keys only while there is more of it than fits', () => {
    let resized = () => {};
    vi.stubGlobal('ResizeObserver', class {
      constructor(told: () => void) { resized = told; }
      observe() {}
      disconnect() {}
    });
    render(<WideTable label="Libraries"><table><tbody><tr><td>Maple Library</td></tr></tbody></table></WideTable>);
    expect(screen.queryByRole('group')).not.toBeInTheDocument();

    const area = screen.getByRole('table').parentElement!;
    const widths = (all: number, shown: number) => {
      Object.defineProperty(area, 'scrollWidth', { value: all, configurable: true });
      Object.defineProperty(area, 'clientWidth', { value: shown, configurable: true });
      act(() => resized());
    };
    widths(600, 320);
    expect(screen.getByRole('group', { name: 'Libraries' })).toHaveAttribute('tabindex', '0');
    widths(600, 600);
    expect(screen.queryByRole('group')).not.toBeInTheDocument();
    expect(area).not.toHaveAttribute('tabindex');
  });
});
