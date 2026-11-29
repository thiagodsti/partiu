import { describe, it, expect, vi } from 'vitest';
import { render } from '@testing-library/svelte';
import { readable } from 'svelte/store';

vi.mock('../lib/i18n', () => ({
  t: readable((key: string, opts?: { values?: Record<string, string> }) =>
    opts?.values ? `${key}:${Object.values(opts.values).join('|')}` : key,
  ),
}));

import PresenceBadges from './PresenceBadges.svelte';

describe('PresenceBadges', () => {
  it('one initial per person, named in the label', () => {
    const { getAllByTestId } = render(PresenceBadges, {
      viewers: [
        { user_id: 1, username: 'thiago', page: 'trip' },
        { user_id: 2, username: 'barbara', page: 'plan' },
      ],
    });
    const badges = getAllByTestId('presence-badge');
    expect(badges.map((b) => b.textContent?.trim())).toEqual(['T', 'B']);
    expect(badges[1].getAttribute('aria-label')).toBe('presence.viewing:barbara|presence.page_plan');
  });

  it('nothing at all when you are alone', () => {
    const { queryByTestId } = render(PresenceBadges, { viewers: [] });
    expect(queryByTestId('presence')).toBeNull();
  });
});
