/**
 * A trip page's live stream: who else has the trip open, and when someone
 * else changes it (backend/presence). Server-Sent Events: the open stream is
 * the presence, so there is no heartbeat. The browser reconnects a dropped
 * stream by itself and sends the last event id, from which the server tells
 * it about anything written meanwhile. A hidden tab closes its stream — a
 * phone in a pocket is not looking — and opens a new one, with that id, when
 * it comes back.
 */
import { liveUrl, type LiveEvent, type PresencePage, type TripViewer } from '../api/client';

export interface PresenceHandlers {
  onViewers: (viewers: TripViewer[]) => void;
  /** Someone else changed the trip; `by` is their username when known. */
  onChange?: (by: string | null) => void;
  /** The stream first opened. Data a page finished reading *before* this
   * may predate a write made just before the subscription, which no event
   * will report: a page that had already loaded re-reads once, quietly. */
  onOpen?: () => void;
}

const RETRY_FIRST_MS = 3_000;
const RETRY_MAX_MS = 60_000;

/** Opens the stream; the returned function closes it. */
export function watchTrip(tripId: string, page: PresencePage, handlers: PresenceHandlers): () => void {
  // No EventSource (a very old browser, a test DOM): the pages work alone.
  if (typeof EventSource === 'undefined') return () => {};
  let source: EventSource | null = null;
  let lastEventId: string | null = null;
  let stopped = false;
  let opened = false;
  let retryMs = RETRY_FIRST_MS;
  let retryTimer: ReturnType<typeof setTimeout> | null = null;

  function onMessage(e: MessageEvent) {
    if (e.lastEventId) lastEventId = e.lastEventId;
    let event: LiveEvent;
    try {
      event = JSON.parse(e.data);
    } catch {
      return;
    }
    if (event.type === 'hello') {
      retryMs = RETRY_FIRST_MS;
      handlers.onViewers(event.viewers);
      if (event.changed) handlers.onChange?.(event.changed_by);
      if (!opened) {
        opened = true;
        handlers.onOpen?.();
      }
    } else if (event.type === 'presence') {
      handlers.onViewers(event.viewers);
    } else if (event.type === 'change' && !event.mine) {
      handlers.onChange?.(event.by);
    }
  }

  function close() {
    if (retryTimer) clearTimeout(retryTimer);
    retryTimer = null;
    source?.close();
    source = null;
  }

  function open() {
    if (stopped || source || document.hidden) return;
    const es = new EventSource(liveUrl(tripId, page, lastEventId));
    es.onmessage = onMessage;
    // No longer on the trip (taken off it while open): stop for good.
    es.addEventListener('gone', () => {
      stopped = true;
      close();
      handlers.onViewers([]);
    });
    es.onerror = () => {
      // Whatever the browser does next, who was there is no longer known: a
      // badge must not outlive a connection that cannot see them leave. The
      // next hello brings them back.
      handlers.onViewers([]);
      // CONNECTING: the browser is retrying by itself. CLOSED: refused
      // (signed out, not on the trip) — nobody to show, and no retry.
      // A non-200 answer (a proxy's 503, a 404) closes the stream for good
      // as far as the browser is concerned: try again, backing off to a
      // minute, so a gateway hiccup does not end live updates for the tab.
      if (es.readyState === EventSource.CLOSED) {
        if (source === es) source = null;
        if (!stopped && !retryTimer) {
          retryTimer = setTimeout(() => {
            retryTimer = null;
            open();
          }, retryMs);
          retryMs = Math.min(retryMs * 2, RETRY_MAX_MS);
        }
      }
    };
    source = es;
  }

  function onVisibility() {
    if (document.hidden) close();
    else open();
  }

  document.addEventListener('visibilitychange', onVisibility);
  open();

  return () => {
    stopped = true;
    document.removeEventListener('visibilitychange', onVisibility);
    close();
  };
}

/** "thiago" → "T". The first letter, whatever script, upper-cased. */
export function initialOf(name: string): string {
  const first = Array.from(name.trim())[0] ?? '?';
  return first.toLocaleUpperCase();
}
