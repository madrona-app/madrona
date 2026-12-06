/**
 * lib/focusWhenLost: focus is put somewhere sensible only when the element
 * that had it was removed, never taken from where someone has put it.
 */
import { describe, it, expect } from 'vitest';
import { useRef, useState } from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import { firstField, focusIfLost, focusIsLost, useFocusWhenLost } from '../../lib/focusWhenLost';

function Opener() {
  const [open, setOpen] = useState(false);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const formRef = useRef<HTMLFormElement>(null);
  useFocusWhenLost(open, () => (open ? firstField(formRef.current) : buttonRef.current));
  return (
    <>
      <button type="button">Elsewhere</button>
      {open ? (
        <form ref={formRef} aria-label="The form">
          <input type="hidden" name="h" />
          <label>Name <input /></label>
          <button type="button" onClick={() => setOpen(false)}>Cancel</button>
        </form>
      ) : (
        <button ref={buttonRef} type="button" onClick={() => setOpen(true)}>Open</button>
      )}
    </>
  );
}

describe('focusWhenLost', () => {
  it('knows when focus is lost, and focuses only then', () => {
    render(<><button type="button">A</button><button type="button">B</button></>);
    document.body.focus();
    expect(focusIsLost()).toBe(true);
    focusIfLost(screen.getByRole('button', { name: 'A' }));
    expect(screen.getByRole('button', { name: 'A' })).toHaveFocus();
    expect(focusIsLost()).toBe(false);
    focusIfLost(screen.getByRole('button', { name: 'B' }));
    expect(screen.getByRole('button', { name: 'A' })).toHaveFocus();
  });

  it('a form opened in its button\'s place takes focus, and gives it back', () => {
    render(<Opener />);
    const open = screen.getByRole('button', { name: 'Open' });
    open.focus();
    fireEvent.click(open);
    expect(screen.getByLabelText('Name')).toHaveFocus();
    const cancel = screen.getByRole('button', { name: 'Cancel' });
    cancel.focus();
    fireEvent.click(cancel);
    expect(screen.getByRole('button', { name: 'Open' })).toHaveFocus();
  });

  it('leaves focus where someone put it', () => {
    render(<Opener />);
    // Opened by a click elsewhere while focus is on another control.
    screen.getByRole('button', { name: 'Elsewhere' }).focus();
    fireEvent.click(screen.getByRole('button', { name: 'Open' }));
    expect(screen.getByRole('button', { name: 'Elsewhere' })).toHaveFocus();
  });
});
