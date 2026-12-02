import { get, type Writable } from 'svelte/store';

/**
 * A setting that paints at once and is saved on the account (theme, accent).
 *
 * Saves go out one after another, so the account ends on the last click even
 * when the person clicks again before the first save answers. Only the latest
 * click's failure rolls back, and it rolls back to the value the account last
 * confirmed — never to a click that was itself never saved, and never over a
 * newer choice. A superseded click's failure is not reported: what the screen
 * shows is the newer choice.
 */
export function accountChoice<T>(store: Writable<T>, save: (value: T) => Promise<unknown>) {
  let confirmed = get(store);
  let latest = 0;
  let queue: Promise<unknown> = Promise.resolve();

  return {
    /** The server reported this value (boot check, sign-in). */
    confirm(value: T) {
      confirmed = value;
    },

    /** Paint `value` now and save it; rejects only if it ends up rolled back. */
    choose(value: T): Promise<void> {
      const click = ++latest;
      store.set(value);
      const saving = queue.then(() => save(value));
      queue = saving.catch(() => {});
      return saving.then(
        () => {
          confirmed = value;
        },
        (err) => {
          if (click !== latest) return;
          store.set(confirmed);
          throw err;
        },
      );
    },
  };
}
