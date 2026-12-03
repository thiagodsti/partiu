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
 *
 * `adopt` is the server reporting the account's value (boot check, sign-in).
 * It also ends whatever was queued before it: on a shared browser a save
 * still waiting from the previous account would otherwise go out with the
 * next one's session and overwrite their choice, and its outcome must not
 * touch the new account's screen or rollback target either.
 */
export function accountChoice<T>(store: Writable<T>, save: (value: T) => Promise<unknown>) {
  let confirmed = get(store);
  let latest = 0;
  let account = 0;
  let queue: Promise<unknown> = Promise.resolve();

  return {
    /** The server reported this value for the signed-in account. */
    adopt(value: T) {
      confirmed = value;
      account++;
    },

    /** Paint `value` now and save it; rejects only if it ends up rolled back. */
    choose(value: T): Promise<void> {
      const click = ++latest;
      const mine = account;
      store.set(value);
      const saving = queue.then(() => (mine === account ? save(value) : undefined));
      queue = saving.catch(() => {});
      return saving.then(
        () => {
          if (mine === account) confirmed = value;
        },
        (err) => {
          if (mine !== account || click !== latest) return;
          store.set(confirmed);
          throw err;
        },
      );
    },
  };
}
