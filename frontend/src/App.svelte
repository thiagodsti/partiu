<script lang="ts">
  import { onMount } from 'svelte';
  import { get } from 'svelte/store';
  import Router, { location } from 'svelte-spa-router';
  import wrap from 'svelte-spa-router/wrap';
  import TabBar from './components/TabBar.svelte';
  import SideRail from './components/SideRail.svelte';
  import TripsListPage from './pages/TripsListPage.svelte';
  import TripDetailPage from './pages/TripDetailPage.svelte';
  import LoginPage from './pages/LoginPage.svelte';
  import SetupPage from './pages/SetupPage.svelte';
  import { authApi, notificationsApi } from './api/client';
  import { currentUser, authLoading } from './lib/authStore';
  import { refreshInvitationCount } from './lib/invitationStore';
  import { applyUserLocale } from './lib/i18n';
  import { applyUserAccent } from './lib/accentStore';
  import { applyUserTheme } from './lib/themeStore';
  import ToastContainer from './components/ToastContainer.svelte';
  import AnnouncementBanner from './components/AnnouncementBanner.svelte';
  import OfflineBanner from './components/OfflineBanner.svelte';
  import { startOfflineSync } from './lib/offline';
  import { outboxNotices, startOutbox } from './lib/outbox';
  import { toasts } from './lib/toastStore';
  import { t } from './lib/i18n';

  const routes = {
    '/': TripsListPage,
    '/trips': TripsListPage,
    '/trips/new': wrap({ asyncComponent: () => import('./pages/AddTripPage.svelte') }),
    '/trips/new/ai': wrap({ asyncComponent: () => import('./pages/PlanTripAiPage.svelte') }),
    '/trips/:id/edit': wrap({ asyncComponent: () => import('./pages/EditTripPage.svelte') }),
    '/trips/:id/plan': wrap({ asyncComponent: () => import('./pages/TripPlanPage.svelte') }),
    '/trips/:id/today': wrap({ asyncComponent: () => import('./pages/TodayPage.svelte') }),
    '/trips/:id': TripDetailPage,
    '/trips/:tripId/flights/:flightId/edit': wrap({ asyncComponent: () => import('./pages/EditFlightPage.svelte') }),
    '/trips/:tripId/flights/:flightId': wrap({ asyncComponent: () => import('./pages/FlightDetailPage.svelte') }),
    '/trips/:tripId/add-transport': wrap({ asyncComponent: () => import('./pages/AddTransportPage.svelte') }),
    '/review-emails': wrap({ asyncComponent: () => import('./pages/EmailReviewPage.svelte') }),
    '/received-emails': wrap({ asyncComponent: () => import('./pages/ReceivedEmailsPage.svelte') }),
    '/stats': wrap({ asyncComponent: () => import('./pages/StatsPage.svelte') }),
    '/stats/map': wrap({ asyncComponent: () => import('./pages/WorldMapPage.svelte') }),
    '/history': wrap({ asyncComponent: () => import('./pages/HistoryPage.svelte') }),
    '/history/:id': TripDetailPage,
    '/history/:tripId/flights/:flightId/edit': wrap({ asyncComponent: () => import('./pages/EditFlightPage.svelte') }),
    '/history/:tripId/flights/:flightId': wrap({ asyncComponent: () => import('./pages/FlightDetailPage.svelte') }),
    '/settings': wrap({ asyncComponent: () => import('./pages/SettingsPage.svelte') }),
    '/admin/users': wrap({ asyncComponent: () => import('./pages/UsersPage.svelte') }),
    '/notifications': wrap({ asyncComponent: () => import('./pages/NotificationsPage.svelte') }),
    '/invitations': wrap({ asyncComponent: () => import('./pages/NotificationsPage.svelte') }),
    '/login': LoginPage,
    '/setup': SetupPage,
  };

  // Auth pages that show no navigation at all — neither rail nor dock.
  const AUTH_ROUTES = new Set(['/login', '/setup']);

  let currentHash = $state(window.location.hash.replace('#', '') || '/');
  // The path alone: `/login?oidc_error=…` is still the login page.
  let showNav = $derived(!AUTH_ROUTES.has(currentHash.split('?')[0]));

  function routeNotFound() {
    window.location.hash = '/trips';
  }

  onMount(() => {
    // Track hash changes to hide the navigation on auth pages, and refresh invitation count on navigation
    const onHashChange = () => {
      currentHash = window.location.hash.replace('#', '') || '/';
      refreshInvitationCount();
    };
    window.addEventListener('hashchange', onHashChange);

    // Poll for invitations + unread notifications every 30 seconds while the tab is open
    const pollInterval = setInterval(refreshInvitationCount, 30_000);

    // Clear app badge when the user opens/returns to the app (signed in only — it 401s otherwise)
    const clearBadge = () => {
      if (document.visibilityState === 'visible' && get(currentUser)) {
        if ('clearAppBadge' in navigator) navigator.clearAppBadge().catch(() => {});
        notificationsApi.clearBadge().catch(() => {});
      }
    };
    document.addEventListener('visibilitychange', clearBadge);

    // Auth check runs async but cleanup is returned synchronously
    (async () => {
      try {
        const user = await authApi.me();
        currentUser.set(user);
        applyUserLocale(user.locale);
        applyUserAccent(user.accent);
        applyUserTheme(user.theme);
        authLoading.set(false);
        refreshInvitationCount();
        // Clear the app badge on load, now that we know someone is signed in
        if ('clearAppBadge' in navigator) navigator.clearAppBadge().catch(() => {});
        notificationsApi.clearBadge().catch(() => {});

        // Redirect away from auth pages if already logged in
        const hash = window.location.hash.replace('#', '');
        if (hash === '/login' || hash === '/setup' || hash === '') {
          window.location.hash = '/trips';
        }
      } catch (err: unknown) {
        authLoading.set(false);
        // Check if setup is required
        const raw = (err as Error)?.message ?? '';
        if (raw === 'setup_required') {
          window.location.hash = '/setup';
        } else {
          // 401 or other — redirect to login
          const hash = window.location.hash.replace('#', '');
          // `/login?oidc_error=…` stays as it is: the login page reads why a
          // sign-in through the provider failed from it.
          if (hash !== '/setup' && !hash.startsWith('/login?')) {
            window.location.hash = '/login';
          }
        }
      }
    })();

    // Once someone is signed in (at boot or after signing in — which does not
    // remount the app): every trip kept for offline use, offline edits sent.
    // Only when the person changes: the user object is replaced on every
    // profile save (language, accent), which must not start a download.
    let syncedFor: string | null = null;
    const stopOffline = currentUser.subscribe((user) => {
      if (!user) {
        syncedFor = null;
        return;
      }
      if (user.id === syncedFor) return;
      syncedFor = user.id;
      startOutbox();
      startOfflineSync();
    });

    // What sending the offline edits has to say, as toasts.
    const stopNotices = outboxNotices.subscribe((list) => {
      if (!list.length) return;
      for (const n of list) {
        const key = n.kind === 'conflict' ? 'offline.conflict' : 'offline.refused';
        toasts.show(get(t)(key, { values: { what: n.label || '—' } }), n.kind === 'refused' ? 'error' : 'info', 8000);
      }
      outboxNotices.set([]);
    });

    // Silently restore push subscription if user previously opted in but subscription was lost
    import('./lib/notifications').then(({ restoreIfNeeded }) => restoreIfNeeded()).catch(() => {});;

    return () => {
      window.removeEventListener('hashchange', onHashChange);
      document.removeEventListener('visibilitychange', clearBadge);
      clearInterval(pollInterval);
      stopNotices();
      stopOffline();
    };
  });
</script>

{#if $authLoading}
  <!-- Blank while checking auth to avoid flash -->
  <div style="display:flex;align-items:center;justify-content:center;height:100%;color:var(--text-muted);">
    Loading...
  </div>
{:else}
  <div class="app-shell" class:with-nav={showNav}>
    <OfflineBanner />
    <AnnouncementBanner />
    <svelte:boundary onerror={(error) => console.error("Page failed to render:", error)}>
      <div class="app-content">
        <!-- A fresh page for every path. The router keeps a page mounted when
             only its parameters change (#/trips/A → #/trips/B), and pages
             read their data once on mount, so the trip page went on showing
             trip A. The query string is not part of $location, so Today's
             ?date= does not remount. -->
        {#key $location}
          <Router {routes} on:routeEvent={routeNotFound} />
        {/key}
      </div>
      {#if showNav}
        <SideRail />
        <TabBar />
      {/if}
      <ToastContainer />
      {#snippet failed()}
        <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;height:100%;gap:1rem;padding:2rem;text-align:center;">
          <p style="color:var(--text-secondary);font-size:1.05rem;">This page didn't load.</p>
          <button class="btn btn-primary" onclick={() => window.location.reload()}>Reload</button>
        </div>
      {/snippet}
    </svelte:boundary>
  </div>
{/if}
