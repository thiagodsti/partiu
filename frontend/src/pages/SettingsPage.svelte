<script lang="ts">
  import { onDestroy } from "svelte";
  import { toasts } from "../lib/toastStore";
  import QRCode from "qrcode";
  import { settingsApi, syncApi, authApi, notificationsApi, sharesApi, emailReviewApi, guestsApi, versionApi, integrationsApi, ApiError } from "../api/client";
  import type { Settings, SyncStatus, NotifPreferences, TrustedUser, Guest, VersionInfo, IntegrationStatus } from "../api/types";
  import LoadingScreen from "../components/LoadingScreen.svelte";
  import EmptyState from "../components/EmptyState.svelte";
  import TopNav from "../components/TopNav.svelte";
  import SyncStatusBar from "../components/SyncStatusBar.svelte";
  import TrashPanel from "../components/TrashPanel.svelte";
  import ActivityPanel from "../components/ActivityPanel.svelte";
  import CalendarSubscriptionsPanel from "../components/CalendarSubscriptionsPanel.svelte";
  import ApiKeysPanel from "../components/ApiKeysPanel.svelte";
  import OidcPanel from "../components/OidcPanel.svelte";
  import ProfilePanel from "../components/ProfilePanel.svelte";
  import AiSuggestionsSettings from "../components/AiSuggestionsSettings.svelte";
  import { currentUser } from "../lib/authStore";
  import { theme, setTheme } from "../lib/themeStore";
  import { accent, setAccent, ACCENTS, DEFAULT_ACCENT } from "../lib/accentStore";
  import { t, locale, setLocale, LOCALES } from "../lib/i18n";

  // ---- State ----
  /** The swatches are unlabelled circles, so the name of the chosen one is
   * spelled out underneath — otherwise the only way to know what "orchid"
   * means is to click it. */
  const accentLabel = $derived(
    ACCENTS.find((a) => a.value === $accent)?.label ?? `settings.accent_${DEFAULT_ACCENT}`,
  );

  let loading = $state(true);
  let error = $state<string | null>(null);

  /** Theme and accent paint at once and roll back when the account save fails. */
  function appearanceSaveFailed() {
    toasts.show($t("settings.appearance_save_error"), "error");
  }
  let currentSettings = $state<Settings | null>(null);
  let syncStatus = $state<SyncStatus | null>(null);
  let airportCount = $state(0);
  /* Airports carrying the size/scheduled-service ranking that name resolution
   * needs. Short of the total means "London" in an itinerary can resolve to
   * London, Ontario — which is exactly how one account's statistics came to
   * claim Canada. It was a startup log line and nothing else, which is why it
   * went unnoticed for months; it belongs where an admin actually looks. */
  let rankedAirports = $state(0);

  const IMAP_PRESETS = [
    { label: "Gmail", host: "imap.gmail.com", port: 993 },
    { label: "Outlook", host: "outlook.office365.com", port: 993 },
    { label: "Zoho", host: "imap.zoho.com", port: 993 },
    { label: "Yahoo", host: "imap.mail.yahoo.com", port: 993 },
  ];

  // Form fields
  let gmailAddress = $state("");
  let appPassword = $state("");
  let imapHost = $state("imap.gmail.com");
  let imapPort = $state(993);

  const imapPreset = $derived(
    IMAP_PRESETS.find((p) => p.host === imapHost && p.port === imapPort)
      ?.label ?? "custom",
  );

  function applyImapPreset(label: string) {
    const preset = IMAP_PRESETS.find((p) => p.label === label);
    if (preset) {
      imapHost = preset.host;
      imapPort = preset.port;
    }
  }
  let syncInterval = $state(10);
  let firstSyncDays = $state(90);
  let smtpEnabled = $state(false);
  let smtpPort = $state(2525);
  let smtpDomain = $state("");
  let smtpRecipient = $state("");
  let smtpAllowedSenders = $state("");
  let mailRouteByRecipient = $state(false);
  // What the server has: the toggle is sent only when changed, so an unrelated
  // save never takes the collector back from an admin who took it meanwhile.
  let savedMailRouteByRecipient = false;
  let mailRouting = $state(false);

  // Immich
  let immichUrl = $state("");
  let immichApiKey = $state("");
  let savingImmich = $state(false);

  // Expenses
  let defaultCurrency = $state("EUR");
  let lastPersistedCurrency = "EUR";
  let currencyMsg = $state("");
  let currencyMsgType = $state<"success" | "error">("success");
  let currencyMsgTimer: ReturnType<typeof setTimeout> | null = null;
  let currencySaveSeq = 0;
  const CURRENCIES = [
    'AED', 'ARS', 'AUD', 'BRL', 'CAD', 'CHF', 'CLP', 'CNY', 'COP',
    'CZK', 'DKK', 'EGP', 'EUR', 'GBP', 'HKD', 'HUF', 'IDR', 'ILS',
    'INR', 'ISK', 'JPY', 'KRW', 'MAD', 'MXN', 'MYR', 'NOK', 'NZD',
    'PEN', 'PHP', 'PLN', 'QAR', 'RON', 'SAR', 'SEK', 'SGD', 'THB',
    'TRY', 'TWD', 'UAH', 'USD', 'ZAR',
  ];

  async function saveCurrency(value: string) {
    const seq = ++currencySaveSeq;
    if (currencyMsgTimer) { clearTimeout(currencyMsgTimer); currencyMsgTimer = null; }
    try {
      await settingsApi.update({ default_currency: value });
      if (seq !== currencySaveSeq) return;
      lastPersistedCurrency = value;
      currencyMsg = $t("settings.saved");
      currencyMsgType = "success";
    } catch (err) {
      if (seq !== currencySaveSeq) return;
      defaultCurrency = lastPersistedCurrency;
      currencyMsg = (err as Error).message;
      currencyMsgType = "error";
    }
    currencyMsgTimer = setTimeout(() => { currencyMsg = ""; currencyMsgTimer = null; }, 2500);
  }
  let immichMsg = $state("");
  let immichMsgType = $state<"success" | "error">("success");
  let testingImmich = $state(false);

  // Notifications — admin VAPID config status
  let vapidConfigured = $state(false);
  let vapidSource = $state("");

  async function loadVapidStatus() {
    try {
      const s = await notificationsApi.vapidStatus();
      vapidConfigured = s.configured;
      vapidSource = s.source;
    } catch { /* non-admin — ignore */ }
  }

  if ($currentUser?.is_admin) loadVapidStatus();

  // Optional integrations — a status list, not a nag. Every one of these is
  // optional by design, so the panel reports what each is and what is lost
  // without it, and nothing interrupts the UI elsewhere.
  let integrations = $state<IntegrationStatus[]>([]);
  let integrationsLoading = $state(true);
  if ($currentUser?.is_admin) {
    integrationsApi
      .list()
      .then((rows) => (integrations = rows))
      .catch(() => {})
      .finally(() => (integrationsLoading = false));
  } else {
    integrationsLoading = false;
  }

  /** Photon is the reason `state` exists rather than a plain boolean: it
   * defaults to komoot's public instance, so "configured" alone would claim
   * credit for something the admin never chose. */
  function integrationTone(i: IntegrationStatus): 'ok' | 'warn' | 'off' {
    if (i.state === 'public_instance') return 'warn';
    return i.configured ? 'ok' : 'off';
  }

  let versionInfo = $state<VersionInfo | null>(null);
  if ($currentUser?.is_admin) {
    versionApi.get().then((v) => (versionInfo = v)).catch(() => {});
  }

  // Notifications — per-user
  let notifStatus = $state<"unsupported" | "denied" | "default" | "subscribed" | "unsubscribed">("default");
  let notifPrefs = $state<NotifPreferences>({ flight_reminder: true, checkin_reminder: true, trip_reminder: true, delay_alert: true, boarding_pass: true, new_flight: true });
  let savingNotifPrefs = $state(false);
  let togglingNotif = $state(false);
  let testingPush = $state(false);
  let notifMsg = $state("");
  let notifMsgType = $state<"success" | "error">("success");

  // UI state
  let savingSettings = $state(false);
  let settingsMsg = $state("");
  let settingsMsgType = $state<"success" | "error" | "info">("info");

  let testingImap = $state(false);
  let imapTestMsg = $state("");
  let imapTestOk = $state(false);

  let fullSyncing = $state(false);
  let reloadingAirports = $state(false);

  let syncPollInterval: ReturnType<typeof setInterval> | null = null;

  // ---- Load ----
  async function load() {
    loading = true;
    error = null;
    try {
      const [s, status, airportData] = await Promise.all([
        settingsApi.get(),
        syncApi.status().catch(() => null),
        settingsApi.airportCount().catch(() => null),
      ]);
      currentSettings = s;
      syncStatus = status;
      airportCount = airportData?.count ?? 0;
      rankedAirports = airportData?.ranked ?? 0;
      if (status?.status === 'running') startSyncPoll();
      // Populate form
      gmailAddress = s.gmail_address ?? "";
      imapHost = s.imap_host ?? "imap.gmail.com";
      imapPort = s.imap_port ?? 993;
      syncInterval = s.sync_interval_minutes ?? 10;
      firstSyncDays = s.first_sync_days ?? 90;
      smtpEnabled = s.smtp_server_enabled ?? false;
      smtpPort = s.smtp_server_port ?? 2525;
      smtpDomain = s.smtp_domain ?? "";
      smtpRecipient =
        s.smtp_recipient_address ||
        (s.smtp_domain && $currentUser
          ? `${$currentUser.username}@${s.smtp_domain}`
          : "");
      smtpAllowedSenders = s.smtp_allowed_senders ?? "";
      mailRouteByRecipient = s.mail_route_by_recipient ?? false;
      savedMailRouteByRecipient = mailRouteByRecipient;
      mailRouting = s.mail_routing ?? false;
      immichUrl = s.immich_url ?? "";
      defaultCurrency = s.default_currency ?? "EUR";
      lastPersistedCurrency = defaultCurrency;
    } catch (err) {
      error = (err as Error).message;
    } finally {
      loading = false;
    }
  }

  load();

  // ---- Sync actions ----
  async function fullSync() {
    if (!confirm($t("settings.full_sync_confirm"))) return;
    fullSyncing = true;
    try {
      await syncApi.fullSync();
      if (syncStatus) syncStatus = { ...syncStatus, status: 'running' };
      startSyncPoll();
    } catch (err) {
      showMsg(`Error: ${(err as Error).message}`, "error");
    } finally {
      fullSyncing = false;
    }
  }

  function startSyncPoll() {
    stopSyncPoll();
    syncPollInterval = setInterval(async () => {
      try {
        const status = await syncApi.status();
        syncStatus = status;
        if (status.status !== "running") {
          stopSyncPoll();
        }
      } catch {
        stopSyncPoll();
      }
    }, 2000);
  }

  function stopSyncPoll() {
    if (syncPollInterval) {
      clearInterval(syncPollInterval);
      syncPollInterval = null;
    }
  }

  onDestroy(stopSyncPoll);

  // ---- Settings form ----
  async function saveSettings(e: Event) {
    e.preventDefault();
    savingSettings = true;
    const data: Record<string, unknown> = {};
    if (gmailAddress.trim()) data.gmail_address = gmailAddress.trim();
    if (appPassword) data.gmail_app_password = appPassword;
    data.imap_host = imapHost.trim();
    data.imap_port = imapPort;
    if ($currentUser?.is_admin) {
      if (!isNaN(syncInterval) && syncInterval > 0)
        data.sync_interval_minutes = syncInterval;
      if (!isNaN(firstSyncDays) && firstSyncDays > 0)
        data.first_sync_days = firstSyncDays;
      data.smtp_server_enabled = smtpEnabled;
      data.smtp_server_port = smtpPort;
      data.smtp_domain = smtpDomain.trim();
      if (mailRouteByRecipient !== savedMailRouteByRecipient)
        data.mail_route_by_recipient = mailRouteByRecipient;
    }
    data.smtp_recipient_address = smtpRecipient.trim();
    data.smtp_allowed_senders = smtpAllowedSenders.trim();
    try {
      await settingsApi.update(data);
      showMsg($t("settings.saved"), "success");
      appPassword = "";
      // What was sent, not the checkbox now: it may have changed meanwhile.
      if (typeof data.mail_route_by_recipient === "boolean")
        savedMailRouteByRecipient = data.mail_route_by_recipient;
    } catch (err) {
      showMsg(`Error: ${(err as Error).message}`, "error");
    } finally {
      savingSettings = false;
    }
  }

  // ---- IMAP test ----
  async function testImapConnection() {
    testingImap = true;
    imapTestMsg = "";
    try {
      const result = await settingsApi.testImap({
        imap_host: imapHost.trim(),
        imap_port: imapPort,
        gmail_address: gmailAddress.trim() || undefined,
        gmail_app_password: appPassword || undefined,
      });
      imapTestMsg = result.message;
      imapTestOk = true;
    } catch (err) {
      imapTestMsg = (err as Error).message;
      imapTestOk = false;
    } finally {
      testingImap = false;
    }
  }

  // ---- Airport reload ----
  async function reloadAirports() {
    reloadingAirports = true;
    try {
      const result = await settingsApi.reloadAirports();
      airportCount = result?.count ?? 0;
      rankedAirports = result?.ranked ?? 0;
      showMsg(
        $t("settings.airports_loaded", {
          values: { n: airportCount.toLocaleString() },
        }),
        "success",
      );
    } catch (err) {
      showMsg(`Error: ${(err as Error).message}`, "error");
    } finally {
      reloadingAirports = false;
    }
  }

  // ---- Notifications ----
  async function loadNotifStatus() {
    const { getStatus, isSupported } = await import("../lib/notifications");
    if (!isSupported()) {
      notifStatus = "unsupported";
      return;
    }
    notifStatus = await getStatus();
    if (notifStatus === "subscribed" || notifStatus === "unsubscribed") {
      try {
        notifPrefs = await notificationsApi.getPreferences();
      } catch { /* ignore */ }
    }
  }

  loadNotifStatus();

  async function togglePushSubscription() {
    togglingNotif = true;
    notifMsg = "";
    try {
      if (notifStatus === "subscribed") {
        const { unsubscribe } = await import("../lib/notifications");
        await unsubscribe();
        notifMsg = $t("settings.notif_disabled_ok");
        notifMsgType = "success";
      } else {
        // Check server is ready before requesting browser permission
        try {
          await notificationsApi.vapidPublicKey();
        } catch {
          notifMsg = $t("settings.notif_not_configured") + ($currentUser?.is_admin ? $t("settings.notif_not_configured_admin") : $t("settings.notif_not_configured_user"));
          notifMsgType = "error";
          return;
        }
        const { subscribe } = await import("../lib/notifications");
        const ok = await subscribe();
        if (ok) {
          notifMsg = $t("settings.notif_enabled_ok");
          notifMsgType = "success";
        } else {
          notifMsg = $t("settings.notif_permission_error");
          notifMsgType = "error";
        }
      }
      const { getStatus } = await import("../lib/notifications");
      notifStatus = await getStatus();
      if (notifStatus === "subscribed") {
        notifPrefs = await notificationsApi.getPreferences();
      }
    } catch (err) {
      notifMsg = (err as Error).message;
      notifMsgType = "error";
    } finally {
      togglingNotif = false;
    }
  }

  async function saveNotifPrefs(e: Event) {
    e.preventDefault();
    savingNotifPrefs = true;
    notifMsg = "";
    try {
      await notificationsApi.updatePreferences(notifPrefs);
      notifMsg = $t("settings.notif_prefs_saved");
      notifMsgType = "success";
    } catch (err) {
      notifMsg = (err as Error).message;
      notifMsgType = "error";
    } finally {
      savingNotifPrefs = false;
    }
  }

  async function sendTestPush() {
    testingPush = true;
    notifMsg = "";
    try {
      const result = await notificationsApi.testPush();
      notifMsg = result.ok ? $t("settings.notif_test_ok") : $t("settings.notif_test_none");
      notifMsgType = result.ok ? "success" : "error";
    } catch (err) {
      notifMsg = (err as Error).message;
      notifMsgType = "error";
    } finally {
      testingPush = false;
    }
  }

  // ---- Immich settings ----
  async function saveImmich(e: Event) {
    e.preventDefault();
    savingImmich = true;
    immichMsg = "";
    try {
      const data: Record<string, string> = { immich_url: immichUrl.trim() };
      if (immichApiKey) data.immich_api_key = immichApiKey;
      await settingsApi.update(data);
      immichMsg = "Immich settings saved";
      immichMsgType = "success";
      immichApiKey = "";
      if (currentSettings) currentSettings = { ...currentSettings, immich_url: immichUrl.trim(), immich_api_key_set: currentSettings.immich_api_key_set || !!immichApiKey };
    } catch (err) {
      immichMsg = (err as Error).message;
      immichMsgType = "error";
    } finally {
      savingImmich = false;
    }
  }

  async function testImmichConnection() {
    testingImmich = true;
    immichMsg = "";
    // Save first so the server has the latest values
    if (immichUrl.trim() || immichApiKey) {
      try {
        const data: Record<string, string> = { immich_url: immichUrl.trim() };
        if (immichApiKey) data.immich_api_key = immichApiKey;
        await settingsApi.update(data);
        immichApiKey = "";
      } catch { /* ignore save error, test will still fail with a clear message */ }
    }
    try {
      const result = await settingsApi.testImmich();
      immichMsg = result.message;
      immichMsgType = "success";
    } catch (err) {
      immichMsg = (err as Error).message;
      immichMsgType = "error";
    } finally {
      testingImmich = false;
    }
  }

  // ---- Msg helper ----
  function showMsg(msg: string, type: "success" | "error" | "info" = "info") {
    settingsMsg = msg;
    settingsMsgType = type;
  }

  // ---- Change password ----
  let currentPw = $state("");
  let newPw = $state("");
  let pwTotpCode = $state("");
  let changingPw = $state(false);
  let pwMsg = $state("");
  let pwMsgType = $state<"success" | "error">("success");

  // A demo instance refuses both of these server-side (403): one visitor
  // turning on 2FA, or changing the shared password, locks everyone else out
  // with no way back in short of shell access. Hide the controls so nobody
  // fills a form only to be turned away by it.
  let isDemo = $derived($currentUser?.demo === true);

  async function changePassword(e: Event) {
    e.preventDefault();
    if (!currentPw || !newPw) return;
    changingPw = true;
    pwMsg = "";
    try {
      const payload: {
        current_password: string;
        new_password: string;
        totp_code?: string;
      } = {
        current_password: currentPw,
        new_password: newPw,
      };
      if ($currentUser?.totp_enabled) payload.totp_code = pwTotpCode;
      await authApi.changePassword(payload);
      pwMsg = "Password changed successfully";
      pwMsgType = "success";
      currentPw = "";
      newPw = "";
      pwTotpCode = "";
    } catch (err) {
      pwMsg = (err as Error).message;
      pwMsgType = "error";
    } finally {
      changingPw = false;
    }
  }

  // ---- 2FA state ----
  // 'idle' | 'setup' | 'enabled' | 'disabling'
  let twoFaState = $derived.by(() => {
    if ($currentUser?.totp_enabled) return "enabled" as const;
    return twoFaSetupActive ? ("setup" as const) : ("idle" as const);
  });

  let twoFaSetupActive = $state(false);
  let twoFaSecret = $state("");
  let twoFaQrSvg = $state("");
  let twoFaCode = $state("");
  let twoFaLoading = $state(false);
  let twoFaMsg = $state("");
  let twoFaMsgType = $state<"success" | "error">("success");

  let disablingTwoFa = $state(false);
  let disableCode = $state("");
  let disablePassword = $state("");
  let disableLoading = $state(false);

  async function startSetup2fa() {
    twoFaLoading = true;
    twoFaMsg = "";
    try {
      const data = await authApi.setup2fa();
      twoFaSecret = data.secret;
      twoFaQrSvg = await QRCode.toString(data.uri, {
        type: "svg",
        margin: 2,
        errorCorrectionLevel: "M",
        color: { dark: "#000000", light: "#ffffff" },
      });
      twoFaCode = "";
      twoFaSetupActive = true;
    } catch (err) {
      twoFaMsg = (err as Error).message;
      twoFaMsgType = "error";
    } finally {
      twoFaLoading = false;
    }
  }

  async function confirmEnable2fa(e: Event) {
    e.preventDefault();
    if (!twoFaCode || twoFaCode.length !== 6) return;
    twoFaLoading = true;
    twoFaMsg = "";
    try {
      await authApi.enable2fa(twoFaCode);
      // Update local store
      if ($currentUser)
        currentUser.set({ ...$currentUser, totp_enabled: true });
      twoFaSetupActive = false;
      twoFaCode = "";
      twoFaMsg = "2FA enabled successfully";
      twoFaMsgType = "success";
    } catch (err) {
      twoFaMsg = (err as Error).message;
      twoFaMsgType = "error";
    } finally {
      twoFaLoading = false;
    }
  }

  async function confirmDisable2fa(e: Event) {
    e.preventDefault();
    if (!disableCode && !disablePassword) return;
    disableLoading = true;
    twoFaMsg = "";
    try {
      const payload: { code?: string; password?: string } = {};
      if (disableCode) payload.code = disableCode;
      if (disablePassword) payload.password = disablePassword;
      await authApi.disable2fa(payload);
      if ($currentUser)
        currentUser.set({ ...$currentUser, totp_enabled: false });
      disablingTwoFa = false;
      disableCode = "";
      disablePassword = "";
      twoFaMsg = "2FA disabled";
      twoFaMsgType = "success";
    } catch (err) {
      twoFaMsg = (err as Error).message;
      twoFaMsgType = "error";
    } finally {
      disableLoading = false;
    }
  }

  function cancelDisable() {
    disablingTwoFa = false;
    disableCode = "";
    disablePassword = "";
  }

  function cancelSetup() {
    twoFaSetupActive = false;
    twoFaCode = "";
    twoFaMsg = "";
  }

  // ---- Ignored senders (email review) ----
  let ignoredSenders = $state<{ domain: string; created_at: string }[]>([]);
  emailReviewApi.ignoredSenders().then((r) => (ignoredSenders = r)).catch(() => {});

  async function stopIgnoring(domain: string) {
    await emailReviewApi.stopIgnoring(domain);
    ignoredSenders = ignoredSenders.filter((s) => s.domain !== domain);
    toasts.show($t("settings.ignored_senders_stopped", { values: { domain } }), "success");
  }

  // ---- Trusted users ----
  let trustedUsers = $state<TrustedUser[]>([]);
  let trustedUsersLoading = $state(false);
  let trustedUserInput = $state('');
  let trustedUserError = $state('');
  let addingTrustedUser = $state(false);

  async function loadTrustedUsers() {
    trustedUsersLoading = true;
    try {
      trustedUsers = await sharesApi.listTrustedUsers();
    } catch { /* ignore */ } finally {
      trustedUsersLoading = false;
    }
  }

  loadTrustedUsers();

  async function addTrustedUser() {
    if (!trustedUserInput.trim()) return;
    addingTrustedUser = true;
    trustedUserError = '';
    try {
      await sharesApi.addTrustedUser(trustedUserInput.trim());
      trustedUserInput = '';
      await loadTrustedUsers();
    } catch (err) {
      trustedUserError = (err as Error).message;
    } finally {
      addingTrustedUser = false;
    }
  }

  async function removeTrustedUser(userId: number) {
    await sharesApi.removeTrustedUser(userId);
    trustedUsers = trustedUsers.filter((u) => u.user_id !== userId);
  }

  // ---- Guests ----
  let guests = $state<Guest[]>([]);
  let guestsLoading = $state(false);
  let newGuestName = $state('');
  let addingGuest = $state(false);
  let guestError = $state('');
  let guestNote = $state('');
  let editingGuestId = $state<number | null>(null);
  let editingGuestName = $state('');
  /* The guest a delete was refused for because they are on trips, held so the
   * "Delete anyway" button knows who it is confirming. Null the moment anything
   * else happens — a confirmation left standing after the question scrolled
   * away is a button that deletes somebody you are no longer looking at. */
  let guestPendingDelete = $state<number | null>(null);

  async function loadGuests() {
    guestsLoading = true;
    try {
      guests = await guestsApi.list();
    } catch { /* ignore */ } finally {
      guestsLoading = false;
    }
  }

  loadGuests();

  async function addGuest() {
    if (!newGuestName.trim()) return;
    addingGuest = true;
    guestError = '';
    guestNote = '';
    guestPendingDelete = null;
    try {
      const created = await guestsApi.create(newGuestName.trim());
      if (created.created) {
        guests = [...guests, { id: created.id, name: created.name, created_at: new Date().toISOString() }].sort((a, b) => a.name.localeCompare(b.name));
      } else {
        // The name already named one of your guests, so the server handed that
        // one back. Appending it would put the same person in the list twice —
        // and a repeated key is a hard error in Svelte, which took the page
        // down rather than showing a duplicate row.
        guestNote = $t('settings.guest_already_exists', { values: { name: created.name } });
      }
      newGuestName = '';
    } catch (err) {
      guestError = (err as Error).message;
    } finally {
      addingGuest = false;
    }
  }

  function startEditGuest(guest: Guest) {
    editingGuestId = guest.id;
    editingGuestName = guest.name;
    guestError = '';
    guestNote = '';
    guestPendingDelete = null;
  }

  function cancelEditGuest() {
    editingGuestId = null;
    editingGuestName = '';
  }

  async function saveGuest(guestId: number) {
    if (!editingGuestName.trim()) return;
    guestError = '';
    try {
      const updated = await guestsApi.update(guestId, editingGuestName.trim());
      guests = guests.map((g) => (g.id === guestId ? updated : g)).sort((a, b) => a.name.localeCompare(b.name));
      editingGuestId = null;
      editingGuestName = '';
    } catch (err) {
      if (err instanceof ApiError && err.code === 'guest_name_taken' && err.params) {
        // Refused rather than merged: two guests becoming one would have to move
        // every expense naming either of them, which nobody asked for.
        guestError = $t('settings.guest_name_taken_error', { values: err.params });
      } else {
        guestError = (err as Error).message;
      }
    }
  }

  async function deleteGuest(guestId: number, force = false) {
    guestError = '';
    guestNote = '';
    try {
      await guestsApi.delete(guestId, force);
      guests = guests.filter((g) => g.id !== guestId);
      guestPendingDelete = null;
    } catch (err) {
      if (err instanceof ApiError && err.code === 'guest_in_use' && err.params) {
        // Unconditional: an expense's reference cannot be left dangling, so
        // there is nothing to confirm here.
        guestPendingDelete = null;
        guestError = $t('settings.guest_in_use_error', { values: err.params });
      } else if (err instanceof ApiError && err.code === 'guest_on_trips' && err.params) {
        // Allowed, but not silently — deleting the address-book entry cascades
        // their roster rows away, taking them off trips this page never shows.
        guestPendingDelete = guestId;
        guestError = $t('settings.guest_on_trips_error', { values: err.params });
      } else {
        guestPendingDelete = null;
        guestError = (err as Error).message;
      }
    }
  }
</script>

<TopNav title={$t("settings.title")} />

<div class="main-content settings-page">
  {#if loading}
    <LoadingScreen icon="⚙" message={$t("settings.loading")} />
  {:else if error}
    <EmptyState
      icon="⚠️"
      title={$t("settings.load_error")}
      description={error}
    />
  {:else}
    <ProfilePanel demo={isDemo} />

    <!-- Sync Status Section -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.sync_status")}</div>
      <SyncStatusBar {syncStatus} style="margin-bottom:var(--space-md)" />

      <button
        class="btn btn-secondary btn-full"
        style="margin-top:var(--space-sm)"
        onclick={fullSync}
        disabled={fullSyncing}
      >
        {fullSyncing ? $t("settings.full_syncing") : $t("settings.full_sync")}
      </button>

    </div>

    <!-- Email Account Section -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.email_account")}</div>

      <form onsubmit={saveSettings}>
        <div class="form-group">
          <label class="form-label" for="gmail-address"
            >{$t("settings.email_address")}</label
          >
          <input
            class="form-input"
            id="gmail-address"
            type="email"
            bind:value={gmailAddress}
            placeholder={$t("settings.email_placeholder")}
            autocomplete="email"
          />
        </div>

        <div class="form-group">
          <label class="form-label" for="app-password"
            >{$t("settings.password")}</label
          >
          <input
            class="form-input"
            id="app-password"
            type="password"
            bind:value={appPassword}
            placeholder={currentSettings?.gmail_app_password_set
              ? $t("settings.password_set")
              : $t("settings.password_placeholder")}
            autocomplete="current-password"
          />
          <div class="form-hint">
            {$t("settings.password_hint")}
          </div>
        </div>

        <div class="form-group">
          <label class="form-label" for="imap-provider"
            >{$t("settings.imap_server")}</label
          >
          <select
            class="form-input"
            id="imap-provider"
            value={imapPreset}
            onchange={(e) =>
              applyImapPreset((e.target as HTMLSelectElement).value)}
            style="margin-bottom:var(--space-sm)"
          >
            {#each IMAP_PRESETS as p}
              <option value={p.label}>{p.label}</option>
            {/each}
            <option value="custom">Custom…</option>
          </select>
          <div style="display:flex;gap:var(--space-sm)">
            <input
              class="form-input"
              id="imap-host"
              type="text"
              bind:value={imapHost}
              placeholder={$t("settings.imap_host_placeholder")}
              style="flex:1"
            />
            <input
              class="form-input"
              id="imap-port"
              type="number"
              bind:value={imapPort}
              min="1"
              max="65535"
              style="width:90px"
            />
          </div>
          <button
            type="button"
            class="btn btn-secondary"
            style="margin-top:var(--space-sm);width:100%"
            disabled={testingImap}
            onclick={testImapConnection}
          >
            {testingImap
              ? $t("settings.testing")
              : $t("settings.test_connection")}
          </button>
          {#if imapTestMsg}
            <div
              style="margin-top:var(--space-xs);font-size:0.8rem;color:{imapTestOk
                ? 'var(--success)'
                : 'var(--danger)'}"
            >
              {imapTestMsg}
            </div>
          {/if}
        </div>

        {#if $currentUser?.is_admin}
          <div class="form-group">
            <label class="form-label" for="sync-interval"
              >{$t("settings.sync_interval")}</label
            >
            <input
              class="form-input"
              id="sync-interval"
              type="number"
              bind:value={syncInterval}
              min="1"
              max="1440"
            />
            <div class="form-hint">{$t("settings.sync_interval_hint")}</div>
          </div>
          <div class="form-group">
            <label class="form-label" for="first-sync-days"
              >{$t("settings.first_sync_days")}</label
            >
            <input
              class="form-input"
              id="first-sync-days"
              type="number"
              bind:value={firstSyncDays}
              min="1"
              max="3650"
            />
            <div class="form-hint">{$t("settings.first_sync_days_hint")}</div>
          </div>
        {/if}

        {#if settingsMsg}
          <div
            style="min-height:24px;margin-bottom:var(--space-sm);color:{settingsMsgType ===
            'success'
              ? 'var(--success)'
              : settingsMsgType === 'error'
                ? 'var(--danger)'
                : 'var(--text-secondary)'}"
          >
            {settingsMsg}
          </div>
        {:else}
          <div style="min-height:24px;margin-bottom:var(--space-sm)"></div>
        {/if}

        <button
          class="btn btn-primary btn-full"
          type="submit"
          disabled={savingSettings}
        >
          {savingSettings ? $t("settings.saving") : $t("settings.save")}
        </button>
      </form>
    </div>

    <!-- Ignored senders (email review) -->
    <div class="settings-section" data-testid="ignored-senders">
      <div class="settings-section-title">{$t("settings.ignored_senders")}</div>
      <p style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)">
        {$t("settings.ignored_senders_desc")}
      </p>
      {#if ignoredSenders.length === 0}
        <p style="font-size:0.875rem;color:var(--text-secondary)">{$t("settings.ignored_senders_none")}</p>
      {:else}
        {#each ignoredSenders as s (s.domain)}
          <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px 0;border-bottom:1px solid var(--border)">
            <span class="mono" style="font-size:0.875rem;overflow-wrap:anywhere">{s.domain}</span>
            <button class="btn btn-secondary btn-sm" onclick={() => stopIgnoring(s.domain)}>
              {$t("settings.ignored_senders_stop")}
            </button>
          </div>
        {/each}
      {/if}
    </div>

    <!-- Inbound SMTP Server (admin only — enable/port) -->
    {#if $currentUser?.is_admin}
      <div class="settings-section">
        <div class="settings-section-title">{$t("settings.inbound_smtp")}</div>
        <div
          style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
        >
          {$t("settings.smtp_desc")}
        </div>

        <form onsubmit={saveSettings}>
          <div class="form-group">
            <label
              class="form-label"
              style="display:flex;align-items:center;gap:var(--space-sm)"
            >
              <input
                type="checkbox"
                bind:checked={smtpEnabled}
                style="width:auto;margin:0"
              />
              {$t("settings.smtp_enable")}
            </label>
          </div>

          <div class="form-group">
            <label class="form-label" for="smtp-domain"
              >{$t("settings.smtp_domain")}</label
            >
            <input
              class="form-input"
              id="smtp-domain"
              type="text"
              bind:value={smtpDomain}
              placeholder={$t("settings.smtp_domain_placeholder")}
            />
            <div class="form-hint">{$t("settings.smtp_domain_hint")}</div>
          </div>

          {#if smtpEnabled}
            <div class="form-group">
              <label class="form-label" for="smtp-port"
                >{$t("settings.smtp_port")}</label
              >
              <input
                class="form-input"
                id="smtp-port"
                type="number"
                bind:value={smtpPort}
                min="1"
                max="65535"
                placeholder="2525"
              />
              <div class="form-hint">{$t("settings.smtp_port_hint")}</div>
            </div>
          {/if}

          {#if settingsMsg}
            <div
              style="min-height:24px;margin-bottom:var(--space-sm);color:{settingsMsgType ===
              'success'
                ? 'var(--success)'
                : settingsMsgType === 'error'
                  ? 'var(--danger)'
                  : 'var(--text-secondary)'}"
            >
              {settingsMsg}
            </div>
          {:else}
            <div style="min-height:24px;margin-bottom:var(--space-sm)"></div>
          {/if}

          <button
            class="btn btn-primary btn-full"
            type="submit"
            disabled={savingSettings}
          >
            {savingSettings ? $t("settings.saving") : $t("settings.save")}
          </button>
        </form>
      </div>
    {/if}

    <!-- Email Forwarding (per-user — shown when the SMTP server or mail routing
         is on; admins always see it to turn routing on) -->
    {#if smtpEnabled || mailRouting || $currentUser?.is_admin}
      <div class="settings-section">
        <div class="settings-section-title">
          {$t("settings.email_forwarding")}
        </div>
        <div
          style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
        >
          {$t("settings.forwarding_desc")}
        </div>
        <a
          href="#/received-emails"
          class="received-link"
          data-testid="received-emails-link"
          style="display:inline-block;margin-bottom:var(--space-md);font-weight:600"
          >{$t("received.settings_link")} →</a
        >

        <form onsubmit={saveSettings}>
          <div class="form-group">
            <label class="form-label" for="smtp-recipient"
              >{$t("settings.your_address")}</label
            >
            <input
              class="form-input"
              id="smtp-recipient"
              type="email"
              bind:value={smtpRecipient}
              placeholder={$t("settings.your_address_placeholder")}
            />
            <div class="form-hint">{$t("settings.your_address_hint")}</div>
          </div>

          <div class="form-group">
            <label class="form-label" for="smtp-senders"
              >{$t("settings.allowed_senders")}</label
            >
            <input
              class="form-input"
              id="smtp-senders"
              type="text"
              bind:value={smtpAllowedSenders}
              placeholder={$t("settings.allowed_senders_placeholder")}
            />
            <div class="form-hint">{$t("settings.allowed_senders_hint")}</div>
          </div>

          {#if $currentUser?.is_admin}
            <div class="form-group">
              <label
                class="form-label"
                style="display:flex;align-items:center;gap:var(--space-sm)"
              >
                <input
                  type="checkbox"
                  data-testid="mail-route-by-recipient"
                  bind:checked={mailRouteByRecipient}
                  style="width:auto;margin:0"
                />
                {$t("settings.mail_route_by_recipient")}
              </label>
              <div class="form-hint">{$t("settings.mail_route_by_recipient_hint")}</div>
            </div>
          {/if}

          {#if settingsMsg}
            <div
              style="min-height:24px;margin-bottom:var(--space-sm);color:{settingsMsgType ===
              'success'
                ? 'var(--success)'
                : settingsMsgType === 'error'
                  ? 'var(--danger)'
                  : 'var(--text-secondary)'}"
            >
              {settingsMsg}
            </div>
          {:else}
            <div style="min-height:24px;margin-bottom:var(--space-sm)"></div>
          {/if}

          <button
            class="btn btn-primary btn-full"
            type="submit"
            disabled={savingSettings}
          >
            {savingSettings ? $t("settings.saving") : $t("settings.save")}
          </button>
        </form>
      </div>
    {/if}

    <!-- Admin: Push Notifications status (keys are auto-generated on startup) -->
    {#if $currentUser?.is_admin}
      <div class="settings-section">
        <div class="settings-section-title">{$t("settings.push_title")}</div>
        <div style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem">
          <span style="width:10px;height:10px;flex-shrink:0;border-radius:50%;background:{vapidConfigured ? 'var(--success)' : 'var(--warning, #f59e0b)'}"></span>
          {#if vapidConfigured}
            {$t("settings.push_ready", { values: { source: vapidSource === "env" ? $t("settings.push_source_env") : $t("settings.push_source_auto") } })}
          {:else}
            {$t("settings.push_not_ready")}
          {/if}
        </div>
      </div>
    {/if}

    <!-- Push Notifications Section -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.notif_title")}</div>
      {#if notifStatus === "unsupported"}
        <p style="font-size:0.875rem;color:var(--text-secondary)">
          {$t("settings.notif_unsupported")}
        </p>
      {:else if notifStatus === "denied"}
        <p style="font-size:0.875rem;color:var(--danger)">
          {$t("settings.notif_denied")}
        </p>
      {:else}
        <p style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)">
          {$t("settings.notif_desc")}
        </p>

        <button
          class="btn {notifStatus === 'subscribed' ? 'btn-secondary' : 'btn-primary'} btn-full"
          disabled={togglingNotif}
          onclick={togglePushSubscription}
          style={notifStatus === "subscribed" ? "border-color:var(--danger);color:var(--danger)" : ""}
        >
          {togglingNotif
            ? $t("settings.notif_toggling")
            : notifStatus === "subscribed"
              ? $t("settings.notif_disable")
              : $t("settings.notif_enable")}
        </button>

        {#if notifStatus === "subscribed"}
          <form onsubmit={saveNotifPrefs} style="margin-top:var(--space-md)">
            <div class="settings-section-title" style="font-size:0.875rem;margin-bottom:var(--space-sm)">{$t("settings.notif_what")}</div>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.flight_reminder} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_flight_reminder")}
            </label>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.checkin_reminder} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_checkin_reminder")}
            </label>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.trip_reminder} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_trip_reminder")}
            </label>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.delay_alert} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_delay_alert")}
            </label>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.boarding_pass} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_boarding_pass")}
            </label>
            <label style="display:flex;align-items:center;gap:var(--space-sm);font-size:0.875rem;margin-bottom:var(--space-sm);cursor:pointer">
              <input type="checkbox" bind:checked={notifPrefs.new_flight} style="flex-shrink:0;width:1rem;height:1rem;margin:0" />
              {$t("settings.notif_new_flight")}
            </label>
            <div style="display:flex;gap:var(--space-sm)">
              <button class="btn btn-primary btn-full" type="submit" disabled={savingNotifPrefs}>
                {savingNotifPrefs ? $t("settings.notif_saving") : $t("settings.notif_save")}
              </button>
              <button class="btn btn-secondary" type="button" disabled={testingPush} onclick={sendTestPush}>
                {testingPush ? $t("settings.notif_testing") : $t("settings.notif_test")}
              </button>
            </div>
          </form>
        {/if}

        {#if notifMsg}
          <p style="font-size:0.875rem;margin-top:var(--space-sm);color:{notifMsgType === 'success' ? 'var(--success)' : 'var(--danger)'}">
            {notifMsg}
          </p>
        {/if}
      {/if}
    </div>

    <AiSuggestionsSettings />

    <!-- Immich Integration Section -->
    <div class="settings-section">
      <div class="settings-section-title">Immich</div>
      <p style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)">
        Connect your self-hosted <a href="https://immich.app" target="_blank" rel="noopener" style="color:var(--accent)">Immich</a> instance to create photo albums from completed trips.
      </p>
      <form onsubmit={saveImmich}>
        <div class="form-group">
          <label class="form-label" for="immich-url">Immich URL</label>
          <input
            class="form-input"
            id="immich-url"
            type="url"
            bind:value={immichUrl}
            placeholder="https://immich.example.com"
            autocomplete="off"
          />
        </div>
        <div class="form-group">
          <label class="form-label" for="immich-api-key">API Key</label>
          <input
            class="form-input"
            id="immich-api-key"
            type="password"
            bind:value={immichApiKey}
            placeholder={currentSettings?.immich_api_key_set ? "••••••••  (set — enter new key to change)" : "Paste your Immich API key"}
            autocomplete="off"
          />
        </div>
        {#if immichMsg}
          <p style="font-size:0.875rem;margin-bottom:var(--space-sm);color:{immichMsgType === 'success' ? 'var(--success)' : 'var(--danger)'}">
            {immichMsg}
          </p>
        {/if}
        <div style="display:flex;gap:var(--space-sm)">
          <button class="btn btn-primary btn-full" type="submit" disabled={savingImmich}>
            {savingImmich ? "Saving…" : "Save Immich Settings"}
          </button>
          <button
            class="btn btn-secondary"
            type="button"
            disabled={testingImmich}
            onclick={testImmichConnection}
          >
            {testingImmich ? "…" : "Test"}
          </button>
        </div>
      </form>
    </div>

    <!-- Airport Data Section -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.airports")}</div>
      <div
        style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
      >
        {#if airportCount > 0}
          {$t("settings.airports_loaded", {
            values: { n: airportCount.toLocaleString() },
          })}
        {:else}
          {$t("settings.airports_none")} Download <code>airports.csv</code> from
          <a href="https://ourairports.com/data/airports.csv" target="_blank"
            >ourairports.com</a
          >
          and place it in the <code>data/</code> directory.
        {/if}
      </div>
      {#if airportCount > 0 && rankedAirports < airportCount}
        <p class="form-warning">
          {$t("settings.airports_unranked", {
            values: { n: (airportCount - rankedAirports).toLocaleString() },
          })}
        </p>
      {/if}
      {#if airportCount > 0}
        <button
          class="btn btn-secondary"
          disabled={reloadingAirports}
          onclick={reloadAirports}
        >
          {reloadingAirports
            ? $t("settings.reloading_airports")
            : $t("settings.reload_airports")}
        </button>
      {/if}
    </div>

    <!-- Admin: User Management -->
    {#if $currentUser?.is_admin}
      <div class="settings-section">
        <div class="settings-section-title">{$t("settings.admin")}</div>
        <a
          href="#/admin/users"
          class="btn btn-secondary btn-full"
          style="display:block;text-align:center;"
        >
          {$t("settings.manage_users")}
        </a>
      </div>
    {/if}

    <!-- Admin: Version info -->
    {#if $currentUser?.is_admin && versionInfo}
      <div class="settings-section">
        <div class="settings-section-title">{$t("settings.version")}</div>
        <div style="display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:var(--space-xs)">
          <span style="font-size:0.875rem;color:var(--text-secondary)">
            {$t("settings.running_version")}
            <strong style="color:var(--text-primary);font-family:monospace">{versionInfo.current_version}</strong>
          </span>
          {#if versionInfo.update_available}
            <a
              href="https://github.com/thiagodsti/partiu/releases/latest"
              target="_blank"
              rel="noopener noreferrer"
              class="btn btn-primary btn-sm"
            >
              ↑ {$t("settings.update_available")} {versionInfo.latest_version}
            </a>
          {:else if versionInfo.latest_version}
            <span style="font-size:0.8rem;color:var(--success,#22c55e)">✓ {$t("settings.up_to_date")}</span>
          {/if}
        </div>
      </div>
    {/if}

    <!-- Admin: optional integrations -->
    {#if $currentUser?.is_admin}
      <div class="settings-section">
        <div class="settings-section-title">{$t("settings.integrations")}</div>
        <p style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)">
          {$t("settings.integrations_desc")}
        </p>
        {#if integrationsLoading}
          <p style="font-size:0.875rem;color:var(--text-secondary)">Loading…</p>
        {:else}
          {#each integrations as integ (integ.key)}
            <div class="integration-row">
              <span class="integration-dot" class:ok={integrationTone(integ) === 'ok'}
                    class:warn={integrationTone(integ) === 'warn'}></span>
              <div class="integration-body">
                <div class="integration-head">
                  <span class="integration-name">{$t(`integrations.${integ.key}`)}</span>
                  <span class="integration-state">{$t(`integrations.state_${integ.state}`)}</span>
                </div>
                <p class="integration-effect">{$t(`integrations.${integ.key}_${integ.state}`)}</p>
                {#if integ.env_var && !integ.configured}
                  <code class="integration-env">{integ.env_var}</code>
                {/if}
              </div>
            </div>
          {/each}
        {/if}
      </div>
    {/if}

    <!-- Two-Factor Authentication -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.2fa")}</div>

      {#if isDemo}
        <p class="demo-locked">{$t("demo.locked_2fa")}</p>
      {:else}
      {#if twoFaMsg}
        <div
          style="font-size:0.875rem;margin-bottom:var(--space-sm);color:{twoFaMsgType ===
          'success'
            ? 'var(--success)'
            : 'var(--danger)'}"
        >
          {twoFaMsg}
        </div>
      {/if}

      {#if twoFaState === "enabled"}
        <div
          style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
        >
          {$t("settings.2fa_enabled_msg").replace("enabled", "")}
          <strong style="color:var(--success)"
            >{$t("settings.2fa_enabled_badge")}</strong
          >
          {" "}on your account.
        </div>
        {#if disablingTwoFa}
          <form onsubmit={confirmDisable2fa}>
            <div
              style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
            >
              {$t("settings.2fa_disable_hint")}
            </div>
            <div class="form-group">
              <label class="form-label" for="disable-totp-code"
                >{$t("settings.2fa_totp_code")}</label
              >
              <input
                class="form-input"
                id="disable-totp-code"
                type="text"
                inputmode="numeric"
                maxlength="6"
                placeholder={$t("settings.2fa_totp_placeholder")}
                bind:value={disableCode}
                autocomplete="one-time-code"
              />
            </div>
            <div
              style="text-align:center;font-size:0.8rem;color:var(--text-muted);margin-bottom:var(--space-sm)"
            >
              {$t("settings.2fa_or")}
            </div>
            <div class="form-group">
              <label class="form-label" for="disable-pw"
                >{$t("settings.2fa_current_pw")}</label
              >
              <input
                class="form-input"
                id="disable-pw"
                type="password"
                bind:value={disablePassword}
                placeholder={$t("settings.2fa_current_pw_placeholder")}
                autocomplete="current-password"
              />
            </div>
            <div style="display:flex;gap:var(--space-sm)">
              <button
                class="btn btn-secondary"
                type="button"
                onclick={cancelDisable}
                disabled={disableLoading}
              >
                {$t("settings.cancel")}
              </button>
              <button
                class="btn btn-primary"
                type="submit"
                style="flex:1;border-color:var(--danger);background:var(--danger)"
                disabled={disableLoading || (!disableCode && !disablePassword)}
              >
                {disableLoading
                  ? $t("settings.2fa_disabling")
                  : $t("settings.2fa_disable")}
              </button>
            </div>
          </form>
        {:else}
          <button
            class="btn btn-secondary btn-full"
            style="border-color:var(--danger);color:var(--danger)"
            onclick={() => {
              disablingTwoFa = true;
              twoFaMsg = "";
            }}
          >
            {$t("settings.2fa_disable")}
          </button>
        {/if}
      {:else if twoFaState === "setup"}
        <div
          style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
        >
          {$t("settings.2fa_setup_hint")}
        </div>
        {#if twoFaQrSvg}
          <div style="text-align:center;margin-bottom:var(--space-md)">
            <!-- eslint-disable-next-line svelte/no-at-html-tags -->
            <div
              style="display:inline-block;width:260px;height:260px;padding:12px;background:#fff;border-radius:var(--radius-sm);border:1px solid var(--border)"
            >
              {@html twoFaQrSvg}
            </div>
          </div>
        {/if}
        <div
          style="font-size:0.8rem;color:var(--text-muted);margin-bottom:var(--space-md);word-break:break-all"
        >
          {$t("settings.2fa_manual_key")}
          <code style="font-size:0.85rem">{twoFaSecret}</code>
        </div>
        <form onsubmit={confirmEnable2fa}>
          <div class="form-group">
            <label class="form-label" for="enable-totp-code"
              >{$t("settings.2fa_code_label")}</label
            >
            <!-- svelte-ignore a11y_autofocus -->
            <input
              class="form-input"
              id="enable-totp-code"
              type="text"
              inputmode="numeric"
              maxlength="6"
              placeholder="000000"
              bind:value={twoFaCode}
              autocomplete="one-time-code"
              autofocus
            />
          </div>
          <div style="display:flex;gap:var(--space-sm)">
            <button
              class="btn btn-secondary"
              type="button"
              onclick={cancelSetup}
              disabled={twoFaLoading}
            >
              {$t("settings.cancel")}
            </button>
            <button
              class="btn btn-primary"
              type="submit"
              style="flex:1"
              disabled={twoFaLoading || twoFaCode.length !== 6}
            >
              {twoFaLoading
                ? $t("settings.2fa_enabling")
                : $t("settings.2fa_enable")}
            </button>
          </div>
        </form>
      {:else}
        <div
          style="font-size:0.875rem;color:var(--text-secondary);margin-bottom:var(--space-md)"
        >
          {$t("settings.2fa_idle_hint")}
        </div>
        <button
          class="btn btn-primary btn-full"
          disabled={twoFaLoading}
          onclick={startSetup2fa}
        >
          {twoFaLoading
            ? $t("settings.2fa_loading")
            : $t("settings.2fa_idle_btn")}
        </button>
      {/if}
      {/if}
    </div>

    <!-- Appearance -->
    <!-- The OpenID Connect provider: renders only when the server offers it. -->
    <OidcPanel demo={isDemo} autoSignup={currentSettings?.oidc_auto_signup ?? null} />

    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.appearance")}</div>
      <div class="theme-toggle">
        {#each [["system", $t("settings.theme_system")], ["light", $t("settings.theme_light")], ["dark", $t("settings.theme_dark")]] as [value, label]}
          <button
            class="theme-btn"
            class:active={$theme === value}
            onclick={() => setTheme(value as "system" | "light" | "dark").catch(appearanceSaveFailed)}
            >{label}</button
          >
        {/each}
      </div>
      <div class="form-group" style="margin-top:var(--space-md)">
        <span class="form-label">{$t("settings.accent")}</span>
        <div class="accent-row">
          {#each ACCENTS as a}
            <button
              type="button"
              class="accent-swatch"
              class:active={$accent === a.value}
              data-accent-preview={a.value}
              title={$t(a.label)}
              aria-label={$t(a.label)}
              aria-pressed={$accent === a.value}
              onclick={() => setAccent(a.value).catch(appearanceSaveFailed)}
            ></button>
          {/each}
        </div>
        <p class="form-hint">{$t(accentLabel)}</p>
      </div>
      <div class="form-group" style="margin-top:var(--space-md)">
        <label class="form-label" for="language-select"
          >{$t("settings.language")}</label
        >
        <select
          id="language-select"
          class="form-input"
          value={$locale}
          onchange={(e) => setLocale((e.target as HTMLSelectElement).value)}
        >
          {#each LOCALES as loc}
            <option value={loc.value}>{loc.label}</option>
          {/each}
        </select>
      </div>
      <div class="form-group" style="margin-top:var(--space-md)">
        <label class="form-label" for="currency-select"
          >{$t("settings.default_currency")}</label
        >
        <p class="form-hint">{$t("settings.default_currency_hint")}</p>
        <select
          id="currency-select"
          class="form-input"
          bind:value={defaultCurrency}
          onchange={(e) => saveCurrency((e.target as HTMLSelectElement).value)}
        >
          {#each CURRENCIES as c}
            <option value={c}>{c}</option>
          {/each}
        </select>
        {#if currencyMsg}
          <p style="font-size:0.875rem;margin-top:var(--space-xs);color:{currencyMsgType === 'success' ? 'var(--success)' : 'var(--danger)'}">
            {currencyMsg}
          </p>
        {/if}
      </div>
    </div>

    <!-- Change Password -->
    <div class="settings-section">
      <div class="settings-section-title">{$t("settings.change_password")}</div>
      {#if isDemo}
        <p class="demo-locked">{$t("demo.locked_password")}</p>
      {:else}
      <form onsubmit={changePassword}>
        <div class="form-group">
          <label class="form-label" for="cur-pw"
            >{$t("settings.current_pw")}</label
          >
          <input
            class="form-input"
            id="cur-pw"
            type="password"
            bind:value={currentPw}
            placeholder={$t("settings.current_pw_placeholder")}
            autocomplete="off"
          />
        </div>
        <div class="form-group">
          <label class="form-label" for="new-pw">{$t("settings.new_pw")}</label>
          <input
            class="form-input"
            id="new-pw"
            type="password"
            bind:value={newPw}
            placeholder={$t("settings.new_pw_placeholder")}
            autocomplete="new-password"
          />
        </div>
        {#if $currentUser?.totp_enabled}
          <div class="form-group">
            <label class="form-label" for="pw-totp"
              >{$t("settings.pw_totp")}</label
            >
            <input
              class="form-input"
              id="pw-totp"
              type="text"
              inputmode="numeric"
              maxlength="6"
              bind:value={pwTotpCode}
              placeholder={$t("settings.pw_totp_placeholder")}
              autocomplete="one-time-code"
            />
          </div>
        {/if}
        {#if pwMsg}
          <div
            style="font-size:0.875rem;margin-bottom:var(--space-sm);color:{pwMsgType ===
            'success'
              ? 'var(--success)'
              : 'var(--danger)'}"
          >
            {pwMsg}
          </div>
        {/if}
        <button
          class="btn btn-primary btn-full"
          type="submit"
          disabled={changingPw}
        >
          {changingPw
            ? $t("settings.changing_pw")
            : $t("settings.change_pw_btn")}
        </button>
      </form>
      {/if}
    </div>

    <!-- Trusted Users -->
    <div class="settings-section">
      <div class="settings-section-title">{$t('settings.trusted_users')}</div>
      <div class="form-hint" style="margin-bottom:var(--space-sm)">{$t('settings.trusted_users_desc')}</div>
      <div style="display:flex;gap:var(--space-xs);margin-bottom:var(--space-sm)">
        <input
          type="text"
          class="form-input"
          placeholder="Username"
          bind:value={trustedUserInput}
          style="flex:1"
        />
        <button class="btn btn-primary btn-sm" disabled={addingTrustedUser} onclick={addTrustedUser}>
          {$t('settings.add_trusted_user')}
        </button>
      </div>
      {#if trustedUserError}
        <p style="color:var(--error,red);font-size:0.85rem;margin:0 0 var(--space-xs)">{trustedUserError}</p>
      {/if}
      {#if trustedUsersLoading}
        <p style="color:var(--text-muted);font-size:0.85rem">{$t('settings.trusted_users_loading')}</p>
      {:else if trustedUsers.length === 0}
        <p style="color:var(--text-muted);font-size:0.85rem">{$t('settings.trusted_users_empty')}</p>
      {:else}
        <ul style="list-style:none;padding:0;margin:0">
          {#each trustedUsers as tu (tu.user_id)}
            <li style="display:flex;align-items:center;justify-content:space-between;padding:var(--space-xs) 0">
              <span>{tu.username}</span>
              <button class="btn btn-danger btn-sm" onclick={() => removeTrustedUser(tu.user_id)}>
                {$t('settings.remove_trusted_user')}
              </button>
            </li>
          {/each}
        </ul>
      {/if}
    </div>

    <!-- API keys: own component, like the trash, so it loads and fails on its own. -->
    <CalendarSubscriptionsPanel demo={isDemo} />
    <ApiKeysPanel demo={isDemo} />

    <!-- Guests -->
    <!-- Trash and activity: what was deleted, and what happened. Own components
         so they load and fail on their own, without touching this page's state. -->
    <TrashPanel />
    <ActivityPanel />

    <div class="settings-section">
      <div class="settings-section-title">{$t('settings.guests')}</div>
      <div class="form-hint" style="margin-bottom:var(--space-sm)">{$t('settings.guests_desc')}</div>
      <div style="display:flex;gap:var(--space-xs);margin-bottom:var(--space-sm)">
        <input
          type="text"
          class="form-input"
          placeholder={$t('settings.guest_name_placeholder')}
          bind:value={newGuestName}
          onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addGuest(); } }}
          style="flex:1"
        />
        <button class="btn btn-primary btn-sm" disabled={addingGuest || !newGuestName.trim()} onclick={addGuest}>
          {$t('settings.add_guest')}
        </button>
      </div>
      {#if guestError}
        <p style="color:var(--error,red);font-size:0.85rem;margin:0 0 var(--space-xs)">{guestError}</p>
        {#if guestPendingDelete !== null}
          <button class="btn btn-danger btn-sm" style="margin:0 0 var(--space-sm)" onclick={() => deleteGuest(guestPendingDelete!, true)}>
            {$t('settings.guest_delete_anyway')}
          </button>
        {/if}
      {/if}
      {#if guestNote}
        <p style="color:var(--text-muted);font-size:0.85rem;margin:0 0 var(--space-xs)">{guestNote}</p>
      {/if}
      {#if guestsLoading}
        <p style="color:var(--text-muted);font-size:0.85rem">{$t('settings.guests_loading')}</p>
      {:else if guests.length === 0}
        <p style="color:var(--text-muted);font-size:0.85rem">{$t('settings.no_guests_yet')}</p>
      {:else}
        <ul style="list-style:none;padding:0;margin:0">
          {#each guests as guest (guest.id)}
            <li style="display:flex;align-items:center;justify-content:space-between;gap:var(--space-xs);padding:var(--space-xs) 0">
              {#if editingGuestId === guest.id}
                <input
                  type="text"
                  class="form-input"
                  bind:value={editingGuestName}
                  onkeydown={(e) => { if (e.key === 'Enter') { e.preventDefault(); saveGuest(guest.id); } if (e.key === 'Escape') cancelEditGuest(); }}
                  style="flex:1"
                />
                <button class="btn btn-primary btn-sm" disabled={!editingGuestName.trim()} onclick={() => saveGuest(guest.id)}>
                  {$t('settings.save_guest')}
                </button>
                <button class="btn btn-secondary btn-sm" onclick={cancelEditGuest}>
                  {$t('settings.cancel')}
                </button>
              {:else}
                <span>{guest.name}</span>
                <span style="display:flex;gap:var(--space-xs)">
                  <button class="btn btn-secondary btn-sm" onclick={() => startEditGuest(guest)}>
                    {$t('settings.edit_guest')}
                  </button>
                  <button class="btn btn-danger btn-sm" onclick={() => deleteGuest(guest.id)}>
                    {$t('settings.delete_guest')}
                  </button>
                </span>
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    </div>
  {/if}
</div>

<style>
  /* Neutral, not a warning colour: nothing has gone wrong, this install simply
     does not let one visitor change an account everybody shares. */
  .demo-locked {
    margin: 0;
    font-size: 0.875rem;
    color: var(--text-secondary);
  }

  .integration-row {
    display: flex;
    gap: 10px;
    padding: 10px 0;
    border-bottom: 1px solid var(--border);
  }

  .integration-row:last-child {
    border-bottom: none;
  }

  /* Grey by default: an unconfigured optional integration is a choice, not a
     fault, so it must not read as an error. */
  .integration-dot {
    flex-shrink: 0;
    width: 8px;
    height: 8px;
    margin-top: 6px;
    border-radius: 50%;
    background: var(--text-muted, #94a3b8);
  }

  .integration-dot.ok {
    background: var(--success, #16a34a);
  }

  .integration-dot.warn {
    background: var(--warning, #d97706);
  }

  .integration-body {
    min-width: 0;
    flex: 1;
  }

  .integration-head {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 8px;
  }

  .integration-name {
    font-size: 0.9rem;
    font-weight: 600;
  }

  .integration-state {
    font-size: 0.75rem;
    color: var(--text-secondary, #64748b);
  }

  .integration-effect {
    margin: 2px 0 0;
    font-size: 0.8rem;
    color: var(--text-secondary, #64748b);
  }

  .integration-env {
    display: inline-block;
    margin-top: 4px;
    padding: 1px 6px;
    border-radius: 4px;
    background: var(--surface-alt, rgba(100, 116, 139, 0.12));
    font-size: 0.75rem;
  }

  .theme-toggle {
    display: flex;
    gap: var(--space-xs);
    background: var(--bg-primary);
    border: 1px solid var(--border);
    border-radius: var(--radius-sm);
    padding: 3px;
  }

  .theme-btn {
    flex: 1;
    padding: 6px 0;
    border: none;
    border-radius: calc(var(--radius-sm) - 2px);
    background: transparent;
    color: var(--text-secondary);
    font-size: 0.875rem;
    font-weight: 500;
    cursor: pointer;
    transition:
      background 0.15s,
      color 0.15s;
  }

  .theme-btn.active {
    background: var(--accent);
    color: var(--accent-on);
  }

  .accent-row {
    display: flex;
    gap: var(--space-sm);
    flex-wrap: wrap;
  }

  /* Each swatch paints itself with its own preset rather than the live one,
     so the row shows the five choices side by side instead of five copies of
     the current colour. `data-accent-preview` is scoped to this element, which
     is why it is a separate attribute from the `data-accent` on <html>. */
  .accent-swatch {
    width: 34px;
    height: 34px;
    border-radius: 50%;
    border: 2px solid var(--border);
    background: var(--swatch);
    cursor: pointer;
    padding: 0;
    transition: transform 0.12s, border-color 0.12s;
  }

  .accent-swatch:hover {
    transform: scale(1.08);
  }

  /* The selected swatch is ringed rather than ticked: a checkmark inside a
     34px circle has to be drawn in either ink or white, and neither reads on
     all five fills. */
  .accent-swatch.active {
    border-color: var(--text-primary);
    box-shadow: 0 0 0 2px var(--bg-card) inset;
  }

  .accent-swatch[data-accent-preview="sky"] { --swatch: #3d9bff; }
  .accent-swatch[data-accent-preview="ocean"] { --swatch: #2fc3b0; }
  .accent-swatch[data-accent-preview="dusk"] { --swatch: #8b82ff; }
  .accent-swatch[data-accent-preview="orchid"] { --swatch: #ff7ab8; }
  .accent-swatch[data-accent-preview="graphite"] {
    /* Half ink, half paper: the greyscale preset is a different colour in each
       theme, and one flat grey would misrepresent both. */
    --swatch: linear-gradient(135deg, #f2f2f0 0 50%, #17171a 50% 100%);
  }
</style>
