import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, waitFor } from '@testing-library/svelte';
import { tick } from 'svelte';

const { count } = vi.hoisted(() => ({ count: vi.fn() }));

vi.mock('../api/client', () => ({ receivedEmailsApi: { count } }));

vi.mock('../lib/i18n', () => ({
  t: {
    subscribe: (fn: (v: (k: string, o?: { values?: Record<string, unknown> }) => string) => void) => {
      fn((k, o) => (o?.values ? `${k}:${JSON.stringify(o.values)}` : k));
      return () => {};
    },
  },
}));

import ReceivedEmailsNotice from './ReceivedEmailsNotice.svelte';

describe('ReceivedEmailsNotice', () => {
  beforeEach(() => count.mockReset());

  it('says nothing when every forwarded mail worked', async () => {
    count.mockResolvedValue({ count: 0 });
    const { container } = render(ReceivedEmailsNotice);
    await waitFor(() => expect(count).toHaveBeenCalled());
    // Let the answer land and Svelte flush before looking.
    await new Promise((r) => setTimeout(r, 0));
    await tick();
    expect(container.querySelector('[data-testid=received-notice]')).toBeNull();
  });

  it('links to the received list with the count', async () => {
    count.mockResolvedValue({ count: 2 });
    const { container } = render(ReceivedEmailsNotice);
    await waitFor(() => expect(container.querySelector('[data-testid=received-notice]')).not.toBeNull());
    const link = container.querySelector('a')!;
    expect(link.getAttribute('href')).toBe('#/received-emails');
    expect(link.textContent).toContain('received.notice_many:{"count":2}');
  });
});
