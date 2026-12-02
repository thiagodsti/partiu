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

  it('a picked photo opens the framing window and is sent with the framed square', async () => {
    mockUpload.mockResolvedValue({ display_name: null, avatar_version: 'v1' });
    mockDelete.mockResolvedValue({ display_name: null, avatar_version: null });
    const { container } = render(ProfilePanel);
    const file = new File(['x'], 'me.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    const cropper = await screen.findByTestId('avatar-cropper');
    const img = cropper.querySelector('img')!;
    Object.defineProperty(img, 'naturalWidth', { value: 1200 });
    Object.defineProperty(img, 'naturalHeight', { value: 800 });
    await fireEvent.load(img);
    await fireEvent.click(screen.getByRole('button', { name: 'profile.crop_save' }));
    await waitFor(() => expect(mockUpload).toHaveBeenCalledWith(file, { x: 200, y: 0, size: 800 }));
    await waitFor(() => expect(screen.queryByTestId('avatar-cropper')).toBeNull());
    expect(container.querySelector('[data-testid=profile] img')?.getAttribute('src')).toBe('/api/users/7/avatar?v=v1');
    await fireEvent.click(screen.getByRole('button', { name: 'profile.photo_remove' }));
    await waitFor(() => expect(container.querySelector('[data-testid=profile] img')).toBeNull());
    expect(get(currentUser)?.avatar_version).toBeNull();
  });

  it('a photo over the limit is refused before anything is sent', async () => {
    render(ProfilePanel);
    const big = new File(['x'], 'big.jpg', { type: 'image/jpeg' });
    Object.defineProperty(big, 'size', { value: 11 * 1024 * 1024 });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [big] } });
    expect(await screen.findByRole('alert')).toHaveTextContent('profile.photo_too_big:10');
    expect(screen.queryByTestId('avatar-cropper')).toBeNull();
    expect(mockUpload).not.toHaveBeenCalled();
  });

  it('cancelling the framing window sends nothing', async () => {
    render(ProfilePanel);
    const file = new File(['x'], 'me.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    await fireEvent.click(await screen.findByRole('button', { name: 'profile.crop_cancel' }));
    expect(screen.queryByTestId('avatar-cropper')).toBeNull();
    expect(mockUpload).not.toHaveBeenCalled();
  });

  it('a refused photo says why', async () => {
    mockUpload.mockRejectedValue(new Error('That file is not a photo'));
    render(ProfilePanel);
    const file = new File(['x'], 'x.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    const img = (await screen.findByTestId('avatar-cropper')).querySelector('img')!;
    Object.defineProperty(img, 'naturalWidth', { value: 400 });
    Object.defineProperty(img, 'naturalHeight', { value: 400 });
    await fireEvent.load(img);
    await fireEvent.click(screen.getByRole('button', { name: 'profile.crop_save' }));
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('profile.photo_failed:That file is not a photo');
    // Inside the window, which stays open for a retry.
    expect(screen.getByTestId('avatar-cropper')).toContainElement(alert);
  });

  it('the arrows move the photo inside the window', async () => {
    mockUpload.mockResolvedValue({ display_name: null, avatar_version: 'v1' });
    render(ProfilePanel);
    const file = new File(['x'], 'me.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    const cropper = await screen.findByTestId('avatar-cropper');
    const img = cropper.querySelector('img')!;
    Object.defineProperty(img, 'naturalWidth', { value: 1200 });
    Object.defineProperty(img, 'naturalHeight', { value: 800 });
    await fireEvent.load(img);
    const area = cropper.querySelector('.cropper-view')!;
    for (let i = 0; i < 3; i++) await fireEvent.keyDown(area, { key: 'ArrowRight' });
    await fireEvent.click(screen.getByRole('button', { name: 'profile.crop_save' }));
    // 260px window over an 800px-high photo: 3 × 10px is about 92 photo pixels to the right.
    await waitFor(() => expect(mockUpload).toHaveBeenCalled());
    const crop = mockUpload.mock.calls[0][1] as { x: number };
    expect(crop.x).toBeCloseTo(200 + 30 * (800 / 260), 0);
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

  it('a name answer arriving after the photo one does not take the photo away', async () => {
    let answerName: (p: unknown) => void = () => {};
    mockUpdate.mockReturnValue(new Promise((r) => (answerName = r)));
    mockUpload.mockResolvedValue({ display_name: null, avatar_version: 'v1' });
    render(ProfilePanel);
    await fireEvent.input(screen.getByLabelText('profile.name'), { target: { value: 'Bea' } });
    await fireEvent.click(screen.getByRole('button', { name: 'profile.save' }));
    const file = new File(['x'], 'me.jpg', { type: 'image/jpeg' });
    await fireEvent.change(screen.getByTestId('profile-photo-input'), { target: { files: [file] } });
    const img = (await screen.findByTestId('avatar-cropper')).querySelector('img')!;
    Object.defineProperty(img, 'naturalWidth', { value: 400 });
    Object.defineProperty(img, 'naturalHeight', { value: 400 });
    await fireEvent.load(img);
    await fireEvent.click(screen.getByRole('button', { name: 'profile.crop_save' }));
    await waitFor(() => expect(get(currentUser)?.avatar_version).toBe('v1'));
    // The name's answer was sent before the photo existed: no photo in it.
    answerName({ display_name: 'Bea', avatar_version: null });
    await waitFor(() => expect(get(currentUser)?.display_name).toBe('Bea'));
    expect(get(currentUser)?.avatar_version).toBe('v1');
  });
});
