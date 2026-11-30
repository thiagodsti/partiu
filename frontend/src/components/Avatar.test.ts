import { render, fireEvent } from '@testing-library/svelte';
import { describe, it, expect } from 'vitest';
import Avatar from './Avatar.svelte';

describe('Avatar', () => {
  it('shows the photo when there is one', () => {
    const { container } = render(Avatar, { userId: 3, name: 'Bárbara', version: 'v9' });
    expect(container.querySelector('img')?.getAttribute('src')).toBe('/api/users/3/avatar?v=v9');
  });

  it('shows the initial without one, and when the photo fails to load', async () => {
    const { container, rerender } = render(Avatar, { userId: 3, name: 'bárbara', version: null });
    expect(container.textContent?.trim()).toBe('B');
    await rerender({ userId: 3, name: 'bárbara', version: 'v9' });
    await fireEvent.error(container.querySelector('img')!);
    expect(container.querySelector('img')).toBeNull();
    expect(container.textContent?.trim()).toBe('B');
  });
});
