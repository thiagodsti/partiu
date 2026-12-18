import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, fireEvent, waitFor } from '@testing-library/svelte';
import { writable } from 'svelte/store';

const { mockPublicConfig, mockMe, mockUnlink, mockUpdate, mockStartOidc, userStore } = vi.hoisted(
  () => ({
    mockPublicConfig: vi.fn(),
    mockMe: vi.fn(),
    mockUnlink: vi.fn(),
    mockUpdate: vi.fn(),
    mockStartOidc: vi.fn(),
    userStore: { current: null as null | ReturnType<typeof writable> },
  }),
);

vi.mock('../api/client', () => ({
  authApi: { publicConfig: mockPublicConfig, me: mockMe, oidcUnlink: mockUnlink },
  settingsApi: { update: mockUpdate },
}));

vi.mock('../lib/oidc', () => ({
  startOidc: mockStartOidc,
  oidcErrorKey: (code: string) => `oidc.error_${code}`,
}));

vi.mock('../lib/authStore', async () => {
  const { writable: w } = await import('svelte/store');
  userStore.current = w(null);
  return { currentUser: userStore.current };
});

vi.mock('../lib/i18n', () => ({
  t: {
    subscribe: (fn: (v: (k: string) => string) => void) => {
      fn((k: string) => k);
      return () => {};
    },
  },
}));

import OidcPanel from './OidcPanel.svelte';

const enabled = { demo: false, demo_username: '', demo_password: '', oidc_enabled: true, oidc_provider_name: 'Pocket ID' };

function signIn(user: Record<string, unknown>) {
  userStore.current!.set({ id: '1', username: 'thiago', is_admin: false, ...user });
}

describe('OidcPanel', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    window.location.hash = '/settings';
    mockPublicConfig.mockResolvedValue(enabled);
  });

  it('renders nothing when the server offers no provider', async () => {
    mockPublicConfig.mockResolvedValue({ ...enabled, oidc_enabled: false });
    signIn({});
    const { container } = render(OidcPanel);
    await waitFor(() => expect(mockPublicConfig).toHaveBeenCalled());
    expect(container.querySelector('[data-testid="oidc-panel"]')).toBeNull();
  });

  it('links an unlinked account', async () => {
    signIn({ oidc_linked: false });
    mockStartOidc.mockResolvedValue(null);
    const { findByTestId } = render(OidcPanel);
    await fireEvent.click(await findByTestId('oidc-link'));
    expect(mockStartOidc).toHaveBeenCalledWith('link');
  });

  it('unlinks a linked account', async () => {
    signIn({ oidc_linked: true });
    mockUnlink.mockResolvedValue({ ok: true });
    mockMe.mockResolvedValue({ id: '1', username: 'thiago', is_admin: false, oidc_linked: false });
    const { findByText } = render(OidcPanel);
    await fireEvent.click(await findByText('oidc.unlink'));
    await waitFor(() => expect(mockUnlink).toHaveBeenCalled());
    expect(await findByText('oidc.unlinked_msg')).toBeInTheDocument();
  });

  it('offers linking again after an unlink even if reloading the user fails', async () => {
    signIn({ oidc_linked: true });
    mockUnlink.mockResolvedValue({ ok: true });
    mockMe.mockRejectedValue(new Error('offline'));
    const { findByText, findByTestId } = render(OidcPanel);
    await fireEvent.click(await findByText('oidc.unlink'));
    expect(await findByText('oidc.unlinked_msg')).toBeInTheDocument();
    expect(await findByTestId('oidc-link')).toBeInTheDocument();
  });

  it('shows why unlinking was refused', async () => {
    signIn({ oidc_linked: true });
    mockUnlink.mockRejectedValue(new Error('no_password'));
    const { findByText } = render(OidcPanel);
    await fireEvent.click(await findByText('oidc.unlink'));
    expect(await findByText('oidc.error_no_password')).toBeInTheDocument();
  });

  it('lets the admin turn sign-up on', async () => {
    signIn({ is_admin: true });
    mockUpdate.mockResolvedValue({ ok: true });
    const { findByTestId } = render(OidcPanel, { props: { autoSignup: false } });
    const box = (await findByTestId('oidc-auto-signup')) as HTMLInputElement;
    expect(box.checked).toBe(false);
    await fireEvent.click(box);
    await waitFor(() => expect(mockUpdate).toHaveBeenCalledWith({ oidc_auto_signup: true }));
  });

  it('never offers sign-up on a demo or to a non-admin', async () => {
    signIn({ is_admin: true });
    const demo = render(OidcPanel, { props: { demo: true } });
    await demo.findByTestId('oidc-panel');
    expect(demo.queryByTestId('oidc-auto-signup')).toBeNull();
    demo.unmount();

    signIn({ is_admin: false });
    const user = render(OidcPanel);
    await user.findByTestId('oidc-panel');
    expect(user.queryByTestId('oidc-auto-signup')).toBeNull();
  });

  it('confirms a link the provider sent back here', async () => {
    window.location.hash = '/settings?oidc=linked';
    signIn({ oidc_linked: false });
    mockMe.mockResolvedValue({ id: '1', username: 'thiago', is_admin: false, oidc_linked: true });
    const { findByText } = render(OidcPanel);
    expect(await findByText('oidc.linked_msg')).toBeInTheDocument();
    expect(window.location.hash).toBe('#/settings');
  });
});
