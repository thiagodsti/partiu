import { describe, it, expect, vi, beforeEach } from 'vitest';
import { get } from 'svelte/store';

const { mockUpdateMe } = vi.hoisted(() => ({ mockUpdateMe: vi.fn() }));
vi.mock('../api/client', () => ({ authApi: { updateMe: mockUpdateMe } }));

async function load() {
  vi.resetModules();
  return await import('./themeStore');
}

beforeEach(() => {
  mockUpdateMe.mockReset().mockResolvedValue({ ok: true });
  localStorage.clear();
  document.documentElement.removeAttribute('data-theme');
});

describe('theme on the account', () => {
  it("the account's choice wins over this browser's", async () => {
    localStorage.setItem('theme', 'light');
    const { applyUserTheme, theme } = await load();
    applyUserTheme('dark');
    expect(get(theme)).toBe('dark');
    expect(document.documentElement.getAttribute('data-theme')).toBe('dark');
    expect(localStorage.getItem('theme')).toBe('dark');
    expect(mockUpdateMe).not.toHaveBeenCalled();
  });

  it("'system' leaves it to the device", async () => {
    localStorage.setItem('theme', 'dark');
    const { applyUserTheme } = await load();
    applyUserTheme('system');
    expect(document.documentElement.hasAttribute('data-theme')).toBe(false);
  });

  it("an account that never chose keeps this browser's choice and saves it once", async () => {
    localStorage.setItem('theme', 'dark');
    const { applyUserTheme, theme } = await load();
    applyUserTheme(null);
    expect(get(theme)).toBe('dark');
    await new Promise((r) => setTimeout(r, 0));
    expect(mockUpdateMe).toHaveBeenCalledWith({ theme: 'dark' });
  });

  // The migration rides the same queue, so a click right after it goes out second.
  it('a click right after that migration is saved after it, and wins', async () => {
    localStorage.setItem('theme', 'dark');
    let finishMigration!: () => void;
    mockUpdateMe.mockReturnValueOnce(new Promise<void>((r) => (finishMigration = r)));
    const { applyUserTheme, setTheme, theme } = await load();
    applyUserTheme(null);
    const choosing = setTheme('light');
    await new Promise((r) => setTimeout(r, 0));
    // The click waits behind the migration instead of racing it.
    expect(mockUpdateMe.mock.calls.map((c) => c[0])).toEqual([{ theme: 'dark' }]);
    finishMigration();
    await choosing;
    expect(mockUpdateMe.mock.calls.map((c) => c[0])).toEqual([{ theme: 'dark' }, { theme: 'light' }]);
    expect(get(theme)).toBe('light');
  });

  it('nothing chosen anywhere sends nothing', async () => {
    const { applyUserTheme } = await load();
    applyUserTheme(null);
    expect(mockUpdateMe).not.toHaveBeenCalled();
  });

  it('choosing in Settings saves it on the account', async () => {
    const { setTheme, theme } = await load();
    await setTheme('light');
    expect(get(theme)).toBe('light');
    expect(mockUpdateMe).toHaveBeenCalledWith({ theme: 'light' });
  });

  it('a failed save goes back to the previous theme and says so', async () => {
    mockUpdateMe.mockRejectedValueOnce(new Error('offline'));
    localStorage.setItem('theme', 'light');
    const { setTheme, theme } = await load();
    const saving = setTheme('dark');
    expect(get(theme)).toBe('dark');
    await expect(saving).rejects.toThrow('offline');
    expect(get(theme)).toBe('light');
    expect(localStorage.getItem('theme')).toBe('light');
  });
});
