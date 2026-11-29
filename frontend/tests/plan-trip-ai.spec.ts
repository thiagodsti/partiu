/**
 * E2E for planning a trip with AI (#/trips/new/ai), with the AI faked in the
 * browser: every AI endpoint is answered by page.route, so no provider is
 * ever asked and no token is spent (the E2E server runs with no AI at all).
 *
 * The flow a traveller follows: a wish with no destination → destination
 * options on a map-less list (the server has no Photon here) → "Other
 * options" adds to them → pick one → a draft → leave an idea out → ask for a
 * change, undo it → Create → land on the new trip's planner. Create is faked
 * too (the server refuses it without an AI); its real writes are covered by
 * backend/tests/suggestions/test_trip_draft.py.
 */

import { test, expect, type Route } from '@playwright/test';
import { ACCOUNTS } from './support/accounts';
import { signInPage } from './support/session';

test.use({ serviceWorkers: 'block' });

const { username: USER, password: PASS } = ACCOUNTS.aiTripUser;

const OPTIONS = [
  { where: 'Punta Cana', city: 'Punta Cana', country_code: 'DO', why: 'Warm and dry in November', lat: null, lon: null },
  { where: 'Phuket', city: 'Phuket', country_code: 'TH', why: 'Dry season starts', lat: null, lon: null },
];
const MORE = [{ where: 'Aruba', city: 'Oranjestad', country_code: 'AW', why: 'Outside the hurricane belt', lat: null, lon: null }];

const DRAFT = {
  name: 'Punta Cana slowly',
  summary: 'A week of beaches.',
  stops: [
    {
      city: 'Punta Cana',
      country_code: 'DO',
      nights: 5,
      why: 'Beaches',
      lat: null,
      lon: null,
      ideas: [
        { title: 'Bávaro Beach', why: 'Long white sand', category: 'nature', best_time: 'morning', day: 1 },
        { title: 'Hoyo Azul', why: 'A blue cenote', category: 'nature', best_time: 'afternoon', day: 2 },
      ],
    },
    { city: 'Santo Domingo', country_code: 'DO', nights: 2, why: 'Old town', lat: null, lon: null, ideas: [] },
  ],
};
const REVISED = {
  ...DRAFT,
  name: 'Punta Cana longer',
  stops: [{ ...DRAFT.stops[0], nights: 7, ideas: [DRAFT.stops[0].ideas[1]] }],
};

test('a wish becomes options, a draft, a change and a trip — with the AI faked', async ({ page }) => {
  await signInPage(page, USER, PASS);
  const target = await page.request.post('/api/trips', { data: { name: 'E2E AI trip target' } });
  const tripId = (await target.json()).id as string;
  const sent: Record<string, unknown[]> = { destinations: [], draft: [], refine: [], create: [] };
  const answer = (key: string, body: unknown) => async (route: Route) => {
    sent[key].push(route.request().postDataJSON());
    await route.fulfill({ json: typeof body === 'function' ? (body as () => unknown)() : body });
  };
  try {
    await page.route('**/api/suggestions/status', (r) =>
      r.fulfill({ json: { available: true, use_history: false, daily_limit: 40, used_today: 0 } }),
    );
    let destinationCalls = 0;
    await page.route('**/api/suggestions/trip-draft/destinations', async (route) => {
      sent.destinations.push(route.request().postDataJSON());
      await route.fulfill({ json: { options: destinationCalls++ === 0 ? OPTIONS : MORE } });
    });
    await page.route('**/api/suggestions/trip-draft/refine', answer('refine', REVISED));
    await page.route('**/api/suggestions/trip-draft/create', answer('create', { trip_id: tripId }));
    await page.route('**/api/suggestions/trip-draft', answer('draft', DRAFT));

    // The entry on the New trip page appears because the AI is "available".
    await page.goto('/#/trips/new');
    await page.getByTestId('plan-with-ai').click();
    await expect(page).toHaveURL(/#\/trips\/new\/ai$/);

    await page.getByTestId('ai-trip-wish').fill('beach and warm weather');
    await page.getByTestId('ai-trip-start').fill('2026-11-20');
    await page.getByTestId('ai-trip-regions').getByRole('button').filter({ hasText: /Caribbean|Caribe/ }).click();
    await page.getByTestId('ai-trip-ask').click();

    await expect(page.getByTestId('ai-trip-option')).toHaveCount(2);
    await expect(page.getByTestId('ai-trip-option').first()).toContainText('Dominican Republic');
    expect(sent.destinations[0]).toMatchObject({ wish: 'beach and warm weather', regions: ['central_america_caribbean'] });

    // More options are added after the ones shown, which are sent to be left out.
    await page.getByTestId('ai-trip-more-options').click();
    await expect(page.getByTestId('ai-trip-option')).toHaveCount(3);
    expect((sent.destinations[1] as { exclude: string[] }).exclude).toEqual(['Punta Cana', 'Phuket']);

    // Pick the first: the draft is planned for it.
    await page.getByTestId('ai-trip-option').first().getByRole('button').click();
    await expect(page.getByTestId('ai-trip-stop')).toHaveCount(2);
    expect(sent.draft[0]).toMatchObject({ where: 'Punta Cana', wish: 'beach and warm weather' });

    // Leave an idea out, then ask for a change: the draft is sent as edited.
    await page.locator('.idea input[type="checkbox"]').first().uncheck();
    await page.getByTestId('ai-trip-change').fill('one more beach day, skip Santo Domingo');
    await page.getByTestId('ai-trip-refine').click();
    await expect(page.getByTestId('ai-trip-stop')).toHaveCount(1);
    const edited = sent.refine[0] as { draft: { stops: { ideas: { title: string }[] }[] } };
    expect(edited.draft.stops[0].ideas.map((i) => i.title)).toEqual(['Hoyo Azul']);

    // Undo brings the version before back; ask again for the change and keep it.
    await page.getByTestId('ai-trip-undo').click();
    await expect(page.getByTestId('ai-trip-stop')).toHaveCount(2);
    await page.getByTestId('ai-trip-change').fill('one more beach day, skip Santo Domingo');
    await page.getByTestId('ai-trip-refine').click();
    await expect(page.getByTestId('ai-trip-stop')).toHaveCount(1);

    // Create: the edited draft goes out and the new trip's planner opens.
    await page.getByTestId('ai-trip-create').click();
    await expect(page).toHaveURL(new RegExp(`#/trips/${tripId}/plan$`));
    const created = sent.create[0] as { start_date: string; name: string; stops: { nights: number }[] };
    expect(created.start_date).toBe('2026-11-20');
    expect(created.name).toBe('Punta Cana longer');
    expect(created.stops.map((s) => s.nights)).toEqual([7]);
  } finally {
    await page.request.delete(`/api/trips/${tripId}`);
  }
});

test('with no AI on the server, the New trip page offers nothing to click', async ({ page }) => {
  await signInPage(page, USER, PASS);
  await page.goto('/#/trips/new');
  await expect(page.locator('form.page-form')).toBeVisible();
  await expect(page.getByTestId('plan-with-ai')).toHaveCount(0);
});
