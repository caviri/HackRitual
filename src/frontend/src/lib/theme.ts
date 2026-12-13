'use client';

export type ThemeId = 'hacker-solarpunk' | 'paper-grimoire';

export const THEMES: { id: ThemeId; label: string; hint: string }[] = [
  {
    id: 'hacker-solarpunk',
    label: 'hacker-solarpunk',
    hint: 'a terminal that grew lichens',
  },
  {
    id: 'paper-grimoire',
    label: 'paper-grimoire',
    hint: 'iron-gall ink on cream rag',
  },
];

const STORAGE_KEY = 'hackritual:theme';

export function readTheme(fallback: ThemeId = 'hacker-solarpunk'): ThemeId {
  if (typeof window === 'undefined') return fallback;
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (stored === 'hacker-solarpunk' || stored === 'paper-grimoire') return stored;
  } catch { /* Storage can be blocked in embedded events. */ }
  return fallback;
}

export function applyTheme(id: ThemeId, remember = true) {
  if (typeof window === 'undefined') return;
  document.documentElement.setAttribute('data-theme', id);
  if (remember) {
    try { window.localStorage.setItem(STORAGE_KEY, id); } catch { /* Current page only. */ }
  }
}
