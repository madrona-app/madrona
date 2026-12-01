/**
 * AddArea — an "Add a holding" button that opens its form in place, so a
 * workspace section shows what is there and offers one way to add more,
 * rather than every form at once. Opening it puts focus on the form's first
 * field; closing it puts focus back on the button, unless the form says it
 * has moved focus somewhere better (the row just added).
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react';
import { Plus } from 'lucide-react';

const focusRing = 'focus-visible:ring-2 focus-visible:ring-bark/30 focus-visible:ring-offset-2';

export interface AddAreaControls {
  /** Close the form. ``returnFocus`` false: the caller focuses something else. */
  close: (returnFocus?: boolean) => void;
}

export function AddArea({ label, doneLabel, children }: {
  /** The button: "Add a holding". */
  label: string;
  /** A button to close it when the form has no cancel of its own: "Done adding names". */
  doneLabel?: string;
  children: (controls: AddAreaControls) => ReactNode;
}) {
  // Whether it is open, and, once closed, whether focus goes back to the button.
  const [state, setState] = useState({ open: false, returnFocus: false });
  const { open } = state;
  const buttonRef = useRef<HTMLButtonElement>(null);
  const areaRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (state.open) {
      areaRef.current?.querySelector<HTMLElement>('input:not([type=hidden]), select, textarea')?.focus();
    } else if (state.returnFocus) {
      buttonRef.current?.focus();
    }
  }, [state]);

  const close = useCallback((returnFocus = true) => setState({ open: false, returnFocus }), []);

  if (!open) {
    return (
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setState({ open: true, returnFocus: false })}
        className={`btn btn-secondary min-h-[44px] inline-flex items-center gap-2 mt-4 ${focusRing}`}
      >
        <Plus size={16} aria-hidden="true" />
        {label}
      </button>
    );
  }
  return (
    <div ref={areaRef}>
      {children({ close })}
      {doneLabel && (
        <button type="button" onClick={() => close()} className={`btn btn-tertiary min-h-[44px] mt-3 ${focusRing}`}>
          {doneLabel}
        </button>
      )}
    </div>
  );
}
