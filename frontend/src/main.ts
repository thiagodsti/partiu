import './app.css';
import './lib/themeStore'; // apply saved theme before first render
// Imported here, not only from Settings: Settings is lazy-loaded, so a reader
// who chose a non-default accent would otherwise see the default one on every
// page until they happened to open Settings again.
import './lib/accentStore';
import { locale, waitLocale } from './lib/i18n';
import App from './App.svelte';
import { mount } from 'svelte';

// Service Worker Registration
if ('serviceWorker' in navigator) {
  // Reload once a *new* service worker takes over an already controlled tab,
  // so it picks up the new JS/CSS bundle instead of running the old one from
  // memory. Not on the first install: the page is already the latest code,
  // and the worker taking control for the first time (clients.claim) fired
  // the same event — every first visit, and every visit after a worker
  // change, flashed through a pointless reload.
  let hadController = !!navigator.serviceWorker.controller;
  let reloadingForUpdate = false;
  navigator.serviceWorker.addEventListener('controllerchange', () => {
    if (!hadController) {
      hadController = true; // the next change is an update
      return;
    }
    if (reloadingForUpdate) return;
    reloadingForUpdate = true;
    window.location.reload();
  });

  window.addEventListener('load', () => {
    navigator.serviceWorker
      .register('/sw.js')
      .then((reg) => {
        console.log('[SW] Registered:', reg.scope);
        // A backgrounded PWA reopened from the home screen often resumes its
        // existing page instead of doing a fresh navigation, so the browser's
        // own update check never fires. Force one whenever the app regains
        // focus/visibility to catch new deploys promptly.
        document.addEventListener('visibilitychange', () => {
          if (document.visibilityState === 'visible') reg.update();
        });
        window.addEventListener('focus', () => reg.update());
      })
      .catch((err) => console.warn('[SW] Registration failed:', err));
  });
}

// The first language must be loaded before anything renders: its strings
// come in a chunk of their own, and a page that formats a message before it
// arrives throws ("Cannot format a message without first setting the initial
// locale"), so a first visit on a slow connection opened on "This page didn't
// load." instead of the sign-in form. index.html's loader stays up meanwhile.
// English is bundled (lib/i18n), so a failed load falls back to it.
waitLocale()
  .catch(() => locale.set('en'))
  .finally(() => {
    document.getElementById('initial-loader')?.remove();
    mount(App, { target: document.getElementById('app')! });
  });
