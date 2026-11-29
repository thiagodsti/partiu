/**
 * Being on a trip page, told to the server, and the server's answer: who else
 * is here, and whether someone else changed the trip since this page last read
 * it. One heartbeat per `heartbeat_seconds` (15), paused while the tab is
 * hidden — a phone in a pocket is not "looking" — and sent again the moment
 * it comes back, which is also when a change made meanwhile is noticed.
 */
import { presenceApi, type PresencePage, type TripViewer } from '../api/client';

export interface PresenceHandlers {
  onViewers: (viewers: TripViewer[]) => void;
  /** Someone else changed the trip; `by` is their username when known. */
  onChange?: (by: string | null) => void;
}

function newTab(): string {
  return Math.random().toString(36).slice(2, 12) + Date.now().toString(36);
}

/** Starts the heartbeat; the returned function stops it and leaves. */
export function watchTrip(tripId: string, page: PresencePage, handlers: PresenceHandlers): () => void {
  const tab = newTab();
  let since: number | null = null;
  let generation: string | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;
  // One heartbeat at a time: a second one started while the first is out
  // would leave two loops polling and could apply `since` out of order.
  let inFlight = false;
  let again = false;
  let every = 15_000;
  let stopped = false;

  async function beat() {
    if (stopped) return;
    if (timer) clearTimeout(timer);
    timer = null;
    if (inFlight) {
      again = true;
      return;
    }
    inFlight = true;
    try {
      const p = await presenceApi.beat(tripId, tab, page, since, generation);
      if (stopped) return;
      handlers.onViewers(p.viewers);
      if (since !== null && p.changed_by_others) handlers.onChange?.(p.changed_by);
      since = p.revision;
      generation = p.generation;
      every = Math.max(1, p.heartbeat_seconds) * 1000;
    } catch {
      // Offline or signed out: nobody to show, and try again later.
      if (!stopped) handlers.onViewers([]);
    } finally {
      inFlight = false;
    }
    if (stopped || document.hidden) return;
    if (again) {
      again = false;
      beat();
    } else {
      timer = setTimeout(beat, every);
    }
  }

  function onVisibility() {
    if (document.hidden) {
      if (timer) clearTimeout(timer);
      timer = null;
      presenceApi.leave(tripId, tab);
    } else {
      beat();
    }
  }

  function onPageHide() {
    presenceApi.leave(tripId, tab);
  }

  document.addEventListener('visibilitychange', onVisibility);
  window.addEventListener('pagehide', onPageHide);
  beat();

  return () => {
    stopped = true;
    if (timer) clearTimeout(timer);
    document.removeEventListener('visibilitychange', onVisibility);
    window.removeEventListener('pagehide', onPageHide);
    presenceApi.leave(tripId, tab);
  };
}

/** "thiago" → "T". The first letter, whatever script, upper-cased. */
export function initialOf(name: string): string {
  const first = Array.from(name.trim())[0] ?? '?';
  return first.toLocaleUpperCase();
}
