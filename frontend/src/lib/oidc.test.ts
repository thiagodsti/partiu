import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

const { mockStart, mockPoll, mockMe } = vi.hoisted(() => ({
  mockStart: vi.fn(),
  mockPoll: vi.fn(),
  mockMe: vi.fn(),
}));

vi.mock('../api/client', () => ({
  authApi: { oidcStart: mockStart, oidcPoll: mockPoll, me: mockMe },
}));

import { isInstalledApp, oidcErrorKey, pollOidc, startOidc } from './oidc';

function setStandalone(on: boolean) {
  window.matchMedia = vi.fn().mockReturnValue({ matches: on }) as unknown as typeof window.matchMedia;
}

describe('isInstalledApp', () => {
  it('is false in a browser tab', () => {
    setStandalone(false);
    expect(isInstalledApp()).toBe(false);
  });

  it('is true in a standalone window', () => {
    setStandalone(true);
    expect(isInstalledApp()).toBe(true);
  });
});

describe('startOidc', () => {
  beforeEach(() => vi.clearAllMocks());

  it('sends a browser to the provider', async () => {
    setStandalone(false);
    mockStart.mockResolvedValue({ authorization_url: 'https://id/authorize', confirm_code: null });
    const navigate = vi.fn();
    const openWindow = vi.fn();
    expect(await startOidc('login', navigate, openWindow)).toBeNull();
    expect(mockStart).toHaveBeenCalledWith({ purpose: 'login', handoff: false });
    expect(navigate).toHaveBeenCalledWith('https://id/authorize');
    expect(openWindow).not.toHaveBeenCalled();
  });

  it('opens the provider beside the installed app and hands off', async () => {
    setStandalone(true);
    mockStart.mockResolvedValue({ authorization_url: 'https://id/authorize', confirm_code: '0042' });
    const navigate = vi.fn();
    const openWindow = vi.fn().mockReturnValue({});
    const handoff = await startOidc('link', navigate, openWindow);
    expect(mockStart).toHaveBeenCalledWith({ purpose: 'link', handoff: true });
    expect(openWindow).toHaveBeenCalledWith('https://id/authorize');
    expect(navigate).not.toHaveBeenCalled();
    expect(handoff?.confirmCode).toBe('0042');
    handoff?.cancel();
  });

  it('falls back to leaving when no window opens', async () => {
    setStandalone(true);
    mockStart.mockResolvedValue({ authorization_url: 'https://id/authorize', confirm_code: '0042' });
    const navigate = vi.fn();
    expect(await startOidc('login', navigate, () => null)).toBeNull();
    expect(navigate).toHaveBeenCalledWith('https://id/authorize');
  });
});

describe('pollOidc', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });
  afterEach(() => vi.useRealTimers());

  it('waits while pending, then resolves with the user', async () => {
    const user = { id: '1', username: 'thiago', is_admin: true };
    mockPoll.mockResolvedValueOnce({ status: 'pending' }).mockResolvedValueOnce(user);
    const handoff = pollOidc('1234', 10);
    await vi.advanceTimersByTimeAsync(10);
    expect(mockPoll).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(10);
    await expect(handoff.done).resolves.toEqual(user);
  });

  it('resolves "linked" for a link', async () => {
    mockPoll.mockResolvedValue({ status: 'linked' });
    const handoff = pollOidc('1234', 10);
    await vi.advanceTimersByTimeAsync(10);
    await expect(handoff.done).resolves.toBe('linked');
  });

  it('rejects with the server error code', async () => {
    mockPoll.mockRejectedValue(new Error('not_linked'));
    const handoff = pollOidc('1234', 10);
    const outcome = expect(handoff.done).rejects.toThrow('not_linked');
    await vi.advanceTimersByTimeAsync(10);
    await outcome;
  });

  it('takes a vanished flow as signed in when the session says so', async () => {
    const user = { id: '1', username: 'thiago', is_admin: true };
    mockPoll.mockRejectedValue(new Error('expired'));
    mockMe.mockResolvedValue(user);
    const handoff = pollOidc('1234', 10);
    await vi.advanceTimersByTimeAsync(10);
    await expect(handoff.done).resolves.toEqual(user);
  });

  it('reports the expiry when there is no session either', async () => {
    mockPoll.mockRejectedValue(new Error('expired'));
    mockMe.mockRejectedValue(new Error('Not authenticated'));
    const handoff = pollOidc('1234', 10);
    const outcome = expect(handoff.done).rejects.toThrow('expired');
    await vi.advanceTimersByTimeAsync(10);
    await outcome;
  });

  it('does not sign in after a cancel during the session check', async () => {
    mockPoll.mockRejectedValue(new Error('expired'));
    let answer: (u: unknown) => void = () => {};
    mockMe.mockReturnValue(new Promise((resolve) => { answer = resolve; }));
    const handoff = pollOidc('1234', 10);
    let settled = false;
    handoff.done.then(() => { settled = true; }, () => { settled = true; });
    await vi.advanceTimersByTimeAsync(10);
    handoff.cancel();
    answer({ id: '1', username: 'thiago', is_admin: true });
    await vi.advanceTimersByTimeAsync(10);
    expect(settled).toBe(false);
  });

  it('stops polling once cancelled', async () => {
    mockPoll.mockResolvedValue({ status: 'pending' });
    const handoff = pollOidc('1234', 10);
    handoff.cancel();
    await vi.advanceTimersByTimeAsync(50);
    expect(mockPoll).not.toHaveBeenCalled();
  });
});

describe('oidcErrorKey', () => {
  it('maps known codes and falls back for the rest', () => {
    expect(oidcErrorKey('not_linked')).toBe('oidc.error_not_linked');
    expect(oidcErrorKey('weird')).toBe('oidc.error_provider_error');
  });
});
