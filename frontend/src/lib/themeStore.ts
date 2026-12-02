import { get, writable } from 'svelte/store';
import { authApi } from '../api/client';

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

/**
 * Set the theme here and save it on the account. It paints at once; if the
 * save fails it goes back to the previous theme and rejects, so the page can
 * say so — otherwise the next sign-in would quietly undo it.
 */
export async function setTheme(value: Theme): Promise<void> {
  const previous = get(theme);
  theme.set(value);
  try {
    await authApi.updateMe({ theme: value });
  } catch (err) {
    theme.set(previous);
    throw err;
  }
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
    return;
  }
  const local = getCachedTheme();
  if (local !== 'system') authApi.updateMe({ theme: local }).catch(() => {});
}
