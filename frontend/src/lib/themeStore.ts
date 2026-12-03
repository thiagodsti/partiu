import { writable } from 'svelte/store';
import { authApi } from '../api/client';
import { accountChoice } from './accountChoice';

/**
 * Light, dark, or whatever the device says ('system').
 *
 * The choice belongs to the **user**, like the language and the accent
 * (migration 0049): it is saved on the account (`PATCH /api/auth/me`) and
 * comes back on `/api/auth/me` and on signing in, so a new browser — a
 * private window, another laptop — opens the way the person chose. 'system'
 * is stored as such: each device then follows its own light/dark setting
 * (app.css's `prefers-color-scheme`), which is the part that does belong to
 * the device. localStorage only *caches* the last value, so the first paint
 * is right instead of flashing the other theme during the auth round-trip.
 */
export type Theme = 'system' | 'dark' | 'light';

/** Must match backend/auth/service.py's VALID_THEMES. */
export const THEMES: Theme[] = ['system', 'light', 'dark'];

const CACHE_KEY = 'theme';

function normalize(value: string | null | undefined): Theme | null {
  return value === 'system' || value === 'light' || value === 'dark' ? value : null;
}

/** Last known value, used only to paint before the server answers. */
export function getCachedTheme(): Theme {
  try {
    return normalize(localStorage.getItem(CACHE_KEY)) ?? 'system';
  } catch {
    return 'system';
  }
}

function apply(value: Theme) {
  const root = document.documentElement;
  if (value === 'system') {
    root.removeAttribute('data-theme');
  } else {
    root.setAttribute('data-theme', value);
  }
  try {
    localStorage.setItem(CACHE_KEY, value);
  } catch {}
}

// Applied on module load (before the first render) to avoid a flash.
apply(getCachedTheme());

export const theme = writable<Theme>(getCachedTheme());

theme.subscribe(apply);

const choice = accountChoice(theme, (value) => authApi.updateMe({ theme: value }));

/**
 * Set the theme here and save it on the account. It paints at once; a failed
 * save rolls back and rejects so the page can say so (`accountChoice`).
 */
export function setTheme(value: Theme): Promise<void> {
  return choice.choose(value);
}

/**
 * Adopt the theme the server reports for the signed-in user — from the boot
 * check and both sign-in branches, like `applyUserAccent`. An account that
 * never chose one (null: from before the theme was saved there) keeps this
 * browser's choice and sends it up once, so nobody loses the light or dark
 * they had picked; a browser that never chose either leaves it unset.
 */
export function applyUserTheme(value: string | null | undefined) {
  const chosen = normalize(value);
  if (chosen) {
    theme.set(chosen);
    choice.adopt(chosen);
    return;
  }
  const local = getCachedTheme();
  choice.adopt(local);
  // Through the queue, so a click right after cannot be overtaken by this.
  if (local !== 'system') choice.choose(local).catch(() => {});
}
