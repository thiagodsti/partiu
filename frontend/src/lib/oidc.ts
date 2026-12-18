/**
 * Sign-in through an OpenID Connect provider (Pocket ID, Authelia, …), and
 * linking an account to it from Settings. Server side: backend/auth/oidc.py.
 *
 * In a browser the page simply leaves for the provider and comes back to
 * `#/login?oidc=done` (or `#/settings?oidc=linked`) with the session set.
 *
 * The installed app (iOS home-screen PWA) cannot do that: the provider opens in
 * a Safari view with cookies of its own, so a session set there never reaches
 * the app. There the flow is a *handoff* — the app shows a short code, the
 * provider window asks the person to confirm it, and the app polls until the
 * server hands it the session.
 */

import { authApi } from '../api/client';
import type { User } from '../api/types';

/** Whether this is the installed app rather than a browser tab. */
export function isInstalledApp(): boolean {
  const standalone = typeof window.matchMedia === 'function'
    && window.matchMedia('(display-mode: standalone)').matches;
  const iosStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return standalone || iosStandalone;
}

export interface OidcHandoff {
  /** The code to show while the person confirms it in the provider window. */
  confirmCode: string;
  /** Resolves with the signed-in user, or 'linked' for a link from Settings. */
  done: Promise<User | 'linked'>;
  cancel: () => void;
}

export const POLL_INTERVAL_MS = 2000;
// The server forgets a flow after ten minutes (FLOW_TTL_SECONDS).
const POLL_LIMIT_MS = 10 * 60 * 1000;

/**
 * Start a sign-in (or a link). In a browser this navigates away and returns
 * null; in the installed app it opens the provider and returns the handoff.
 */
export async function startOidc(
  purpose: 'login' | 'link',
  navigate: (url: string) => void = (url) => window.location.assign(url),
  openWindow: (url: string) => Window | null = (url) => window.open(url, '_blank'),
): Promise<OidcHandoff | null> {
  const handoff = isInstalledApp();
  const { authorization_url, confirm_code } = await authApi.oidcStart({ purpose, handoff });
  if (!handoff || !confirm_code) {
    navigate(authorization_url);
    return null;
  }
  if (!openWindow(authorization_url)) {
    // No new window to be had: leaving is still better than doing nothing.
    navigate(authorization_url);
    return null;
  }
  return pollOidc(confirm_code);
}

/** Poll until the provider window confirmed (exported for tests). */
export function pollOidc(confirmCode: string, intervalMs = POLL_INTERVAL_MS): OidcHandoff {
  let cancelled = false;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const startedAt = Date.now();

  const done = new Promise<User | 'linked'>((resolve, reject) => {
    const tick = async () => {
      if (cancelled) return;
      try {
        const result = await authApi.oidcPoll();
        if (cancelled) return;
        if ('status' in result && result.status === 'pending') {
          if (Date.now() - startedAt > POLL_LIMIT_MS) {
            reject(new Error('expired'));
            return;
          }
          timer = setTimeout(tick, intervalMs);
          return;
        }
        resolve('status' in result && result.status === 'linked' ? 'linked' : (result as User));
      } catch (err) {
        if (cancelled) return;
        // Where the provider window shares the app's cookies (Android), the
        // callback signs the app in directly and the flow is gone by the next
        // poll — so a vanished flow is first checked against the session.
        if ((err as Error).message === 'expired') {
          try {
            const user = await authApi.me();
            if (!cancelled) resolve(user);
            return;
          } catch {
            // Not signed in after all: report the expiry.
          }
        }
        if (!cancelled) reject(err);
      }
    };
    timer = setTimeout(tick, intervalMs);
  });

  return {
    confirmCode,
    done,
    cancel: () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    },
  };
}

/** The message key for an `oidc_error` code from the server. */
export function oidcErrorKey(code: string): string {
  const known = [
    'not_linked',
    'already_linked',
    'signup_failed',
    'cancelled',
    'expired',
    'provider_error',
    'provider_unavailable',
    'no_password',
  ];
  return `oidc.error_${known.includes(code) ? code : 'provider_error'}`;
}
