import { render, screen, fireEvent, waitFor } from '@testing-library/svelte';
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';

const { mockUpdate, mockUpload, mockDelete } = vi.hoisted(() => ({
  mockUpdate: vi.fn(),
  mockUpload: vi.fn(),
  mockDelete: vi.fn(),
}));

vi.mock('../api/client', () => ({
  profileApi: { update: mockUpdate, uploadAvatar: mockUpload, deleteAvatar: mockDelete },
  avatarUrl: (id: string | number, v: string) => `/api/users/${id}/avatar?v=${v}`,
}));
vi.mock('../lib/shrinkPhoto', () => ({ shrinkPhoto: async (f: File) => f }));
vi.mock('../lib/i18n', async () => {
  const { readable } = await import('svelte/store');
  return {
    t: readable((key: string, opts?: { values?: Record<string, unknown> }) => {
      const v = opts?.values ?? {};
      return Object.keys(v).length ? `${key}:${Object.values(v).join(',')}` : key;
    }),
  };
});

import { currentUser } from '../lib/authStore';
import ProfilePanel from './ProfilePanel.svelte';

const user = { id: '7', username: 'thiago', is_admin: false, smtp_recipient_address: null };

beforeEach(() => {
  vi.clearAllMocks();
  currentUser.set({ ...user, display_name: null, avatar_version: null });
});

describe('ProfilePanel', () => {
  it('saves the name and the signed-in user carries it', async () => {
    mockUpdate.mockResolvedValue({ display_name: 'Thiago', avatar_version: null });
    render(ProfilePanel);
    const input = screen.getByLabelText('profile.name');
    await fireEvent.input(input, { target: { value: ' Thiago ' } });
    await fireEvent.click(screen.getByRole('button', { name: 'profile.save' }));
    await waitFor(() => expect(get(currentUser)?.display_name).toBe('Thiago'));
    expect(mockUpdate).toHaveBeenCalledWith({ display_name: 'Thiago' });
  });

  it('an empty name clears it', async () => {
    currentUser.set({ ...user, display_name: 'Thiago', avatar_version: null });
    mockUpdate.mockResolvedValue({ display_name: null, avatar_version: null });
    render(ProfilePanel);
    await fireEvent.input(screen.getByLabelText('profile.name'), { target: { value: '  ' } });
    await fireEvent.click(screen.getByRole('button', { name: 'profile.save' }));
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({ display_name: null }));
  });

  it('a picked photo is sent and shown; it can be removed again', async () => {
    mockUpload.mockResolvedValue({ display_name: null, avatar_version: 'v1' });
    mockDelete.mockResolvedValue({ display_name: null, avatar_version: null });
    const { container } = render(ProfilePanel);
    const file = new File(['x'], 'me.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    await waitFor(() => expect(container.querySelector('img')?.getAttribute('src')).toBe('/api/users/7/avatar?v=v1'));
    await fireEvent.click(screen.getByRole('button', { name: 'profile.photo_remove' }));
    await waitFor(() => expect(container.querySelector('img')).toBeNull());
    expect(get(currentUser)?.avatar_version).toBeNull();
  });

  it('a refused photo says why', async () => {
    mockUpload.mockRejectedValue(new Error('That file is not a photo'));
    render(ProfilePanel);
    const file = new File(['x'], 'x.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('profile.photo_failed:That file is not a photo');
  });

  it('on a demo there is nothing to change', () => {
    render(ProfilePanel, { demo: true });
    expect(screen.getByText('profile.demo')).toBeInTheDocument();
    expect(screen.queryByLabelText('profile.name')).toBeNull();
    expect(screen.queryByTestId('profile-photo-input')).toBeNull();
  });

  it('a name typed while the save is on its way is kept', async () => {
    let answer: (p: unknown) => void = () => {};
    mockUpdate.mockReturnValue(new Promise((r) => (answer = r)));
    render(ProfilePanel);
    const input = screen.getByLabelText('profile.name') as HTMLInputElement;
    await fireEvent.input(input, { target: { value: 'Bea' } });
    await fireEvent.click(screen.getByRole('button', { name: 'profile.save' }));
    await fireEvent.input(input, { target: { value: 'Carla' } });
    answer({ display_name: 'Bea', avatar_version: null });
    await waitFor(() => expect(get(currentUser)?.display_name).toBe('Bea'));
    expect(input.value).toBe('Carla');
  });
});
