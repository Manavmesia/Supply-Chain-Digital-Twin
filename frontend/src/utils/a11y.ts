import { useEffect, type KeyboardEvent } from 'react';

/** Spread onto a clickable non-button element so Tab reaches it and Enter or Space clicks it. */
export const keyboardButton = {
  role: 'button',
  tabIndex: 0,
  onKeyDown: (e: KeyboardEvent<HTMLElement>) => {
    if (e.target === e.currentTarget && (e.key === 'Enter' || e.key === ' ')) {
      e.preventDefault();
      e.currentTarget.click();
    }
  },
} as const;

/** Closes a dialog or drawer when Escape is pressed. */
export const useEscapeKey = (active: boolean, onEscape: () => void) => {
  useEffect(() => {
    if (!active) return;
    const handle = (e: globalThis.KeyboardEvent) => {
      if (e.key === 'Escape') onEscape();
    };
    document.addEventListener('keydown', handle);
    return () => document.removeEventListener('keydown', handle);
  }, [active, onEscape]);
};
