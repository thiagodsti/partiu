import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render } from '@testing-library/svelte';
import { readable } from 'svelte/store';

const { seen } = vi.hoisted(() => ({ seen: vi.fn() }));

vi.mock('../api/client', () => ({ receivedEmailsApi: { seen } }));

vi.mock('../lib/i18n', () => ({
  t: {
    subscribe: (fn: (v: (k: string, o?: { values?: Record<string, unknown> }) => string) => void) => {
      fn((k, o) => (o?.values ? `${k}:${JSON.stringify(o.values)}` : k));
      return () => {};
    },
  },
  locale: readable('en'),
}));

import WelcomeCard from './WelcomeCard.svelte';
import type { ReceivedEmail } from '../api/client';

const mail: ReceivedEmail = {
  message_id: '<m@t>',
  subject: 'Informações importantes sobre sua viagem',
  sender: 'LATAM <info@latam.com>',
  email_date: null,
  received_at: '2026-12-28T10:00:00+00:00',
  outcome: 'nothing',
  reason: 'airline_no_itinerary',
  detail: 'LATAM',
  trip_id: null,
  trip_name: null,
  seen: false,
};

describe('WelcomeCard', () => {
  beforeEach(() => seen.mockReset().mockResolvedValue(null));

  it('shows the address and says nothing arrived yet', () => {
    const { getByTestId } = render(WelcomeCard, { address: 'ana@teda.work', items: [] });
    expect(getByTestId('welcome-address').textContent).toBe('ana@teda.work');
    expect(getByTestId('welcome-none')).toBeTruthy();
    expect(seen).not.toHaveBeenCalled();
  });

  it('explains what happened to a forwarded mail and marks it seen', () => {
    const { getByTestId } = render(WelcomeCard, { address: 'ana@teda.work', items: [mail] });
    expect(getByTestId('received-item').textContent).toContain('received.why_airline:{"airline":"LATAM"}');
    expect(seen).toHaveBeenCalledWith(['<m@t>']);
  });
});

describe('WelcomeCard dismiss', () => {
  it('removes an explanation on the server and tells the page', async () => {
    const { fireEvent, waitFor } = await import('@testing-library/svelte');
    const client = await import('../api/client');
    const dismiss = vi.fn().mockResolvedValue(null);
    (client.receivedEmailsApi as unknown as { dismiss: typeof dismiss }).dismiss = dismiss;
    const ondismiss = vi.fn();
    const { getByTestId } = render(WelcomeCard, { address: 'a@b.c', items: [mail], ondismiss });
    await fireEvent.click(getByTestId('received-dismiss'));
    await waitFor(() => expect(ondismiss).toHaveBeenCalledWith('<m@t>'));
    expect(dismiss).toHaveBeenCalledWith(['<m@t>']);
  });
});
