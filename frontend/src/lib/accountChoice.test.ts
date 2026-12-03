import { describe, it, expect, vi } from 'vitest';
import { get, writable } from 'svelte/store';
import { accountChoice } from './accountChoice';

/** A save whose answer the test decides, one call at a time. */
function controlledSave() {
  const calls: { value: string; ok: () => void; fail: (e: Error) => void }[] = [];
  const save = vi.fn(
    (value: string) =>
      new Promise<void>((resolve, reject) => {
        calls.push({ value, ok: resolve, fail: reject });
      }),
  );
  return { save, calls };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('accountChoice', () => {
  it('paints at once and keeps the value once saved', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    const saving = choice.choose('b');
    expect(get(store)).toBe('b');
    await flush();
    calls[0].ok();
    await saving;
    expect(get(store)).toBe('b');
  });

  it('a failed save goes back to the confirmed value and rejects', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const saving = accountChoice(store, save).choose('b');
    await flush();
    calls[0].fail(new Error('offline'));
    await expect(saving).rejects.toThrow('offline');
    expect(get(store)).toBe('a');
  });

  it('sends the saves in click order, one at a time', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    void choice.choose('b');
    void choice.choose('c');
    await flush();
    expect(calls.map((c) => c.value)).toEqual(['b']);
    calls[0].ok();
    await flush();
    expect(calls.map((c) => c.value)).toEqual(['b', 'c']);
  });

  // The older click failing must not undo the newer one, and is not reported.
  it("an older click's failure leaves the newer choice alone", async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    const first = choice.choose('b');
    const second = choice.choose('c');
    await flush();
    calls[0].fail(new Error('offline'));
    await expect(first).resolves.toBeUndefined();
    expect(get(store)).toBe('c');
    await flush();
    calls[1].ok();
    await second;
    expect(get(store)).toBe('c');
  });

  // Rolling back to the first click would restore a value that was never saved.
  it('when both fail it goes back to the last confirmed value, not the first click', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    const first = choice.choose('b');
    const second = choice.choose('c');
    await flush();
    calls[0].fail(new Error('offline'));
    await first;
    await flush();
    calls[1].fail(new Error('offline'));
    await expect(second).rejects.toThrow('offline');
    expect(get(store)).toBe('a');
  });

  it('the latest failing after an earlier success goes back to that success', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    void choice.choose('b');
    const second = choice.choose('c');
    await flush();
    calls[0].ok();
    await flush();
    calls[1].fail(new Error('offline'));
    await expect(second).rejects.toThrow('offline');
    expect(get(store)).toBe('b');
  });

  it('a value the server reported becomes the rollback target', async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    store.set('server');
    choice.adopt('server');
    const saving = choice.choose('b');
    await flush();
    calls[0].fail(new Error('offline'));
    await expect(saving).rejects.toThrow();
    expect(get(store)).toBe('server');
  });

  // A shared browser: A's queued save must not go out with B's session.
  it("adopting a new account's value drops what was still queued", async () => {
    const store = writable('a');
    const { save, calls } = controlledSave();
    const choice = accountChoice(store, save);
    const inFlight = choice.choose('b');
    const queued = choice.choose('c');
    await flush();
    store.set('server-b');
    choice.adopt('server-b');
    calls[0].fail(new Error('signed out'));
    await inFlight;
    await queued;
    await flush();
    expect(calls.map((c) => c.value)).toEqual(['b']);
    expect(get(store)).toBe('server-b');
  });
});
