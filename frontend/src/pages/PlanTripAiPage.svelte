<script lang="ts">
  /**
   * A trip planned by the AI from a few lines: where, when, how long, the pace
   * and what you like. The answer is a draft — name, route of cities with
   * nights, ideas per day — that nothing has written yet; you rename it, change
   * the nights, drop a city or an idea, or ask again, and only "Create trip"
   * writes it (backend/suggestions/trip_draft.py), as an ordinary trip whose
   * stops and ideas then live in the planner. Proposing counts against the
   * daily AI limit; creating asks the AI nothing.
   */
  import { push } from 'svelte-spa-router';
  import { suggestionsApi } from '../api/client';
  import type { DestinationOption, DraftStop, SuggestInterest, SuggestionsStatus, TripDraft, TripPace, TripRegion } from '../api/types';
  import TopNav from '../components/TopNav.svelte';
  import FormSection from '../components/FormSection.svelte';
  import { t, locale } from '../lib/i18n';
  import { ideaDate, stopSpans, totalNights } from '../lib/tripDraft';
  import { INTERESTS, PACES, REGIONS } from '../lib/interests';
  import { countryName } from '../lib/countries';
  import { PLAN_COLORS } from '../lib/planColors';
  import PlanMap, { type MapCity, type MapLine, type MapPoint } from '../components/PlanMap.svelte';

  const ERRORS: Record<string, string> = {
    daily_limit: 'suggest.error_daily_limit',
    ai_unreachable: 'suggest.error_unreachable',
    ai_misconfigured: 'suggest.error_misconfigured',
    ai_bad_answer: 'suggest.error_bad_answer',
    ai_not_configured: 'suggest.error_misconfigured',
  };

  let status = $state<SuggestionsStatus | null>(null);
  let statusLoaded = $state(false);
  suggestionsApi
    .status()
    .then((s) => (status = s))
    .catch(() => (status = null))
    .finally(() => (statusLoaded = true));

  let where = $state('');
  let leavingFrom = $state('');
  let startDate = $state('');
  let nights = $state(7);
  let pace = $state<TripPace>('normal');
  let picked = $state(new Set<SuggestInterest>());
  /** Continents to choose in, used only while no destination is named. */
  let regions = $state(new Set<TripRegion>());

  function toggleRegion(key: TripRegion) {
    const next = new Set(regions);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    regions = next;
  }
  let wish = $state('');

  let draft = $state<TripDraft | null>(null);
  /** With no destination, the AI first offers a few to choose from. */
  let options = $state<DestinationOption[]>([]);
  /** The first day the draft was asked for. The field can be changed (or
   * cleared) afterwards: a real date moves the draft, anything else keeps it. */
  let draftStart = $state('');
  const start = $derived(/^\d{4}-\d{2}-\d{2}$/.test(startDate) ? startDate : draftStart);
  /** Ideas left out of the trip, by stop index and idea index. */
  let dropped = $state(new Set<string>());
  let asking = $state(false);
  let creating = $state(false);
  /** What to change in the draft, and the version before the last change. */
  let change = $state('');
  let refining = $state(false);
  let previous = $state<{ draft: TripDraft; dropped: Set<string> } | null>(null);
  let error = $state<string | null>(null);

  // A wish ("beach and warm weather") or a destination: one is enough.
  const canAsk = $derived(
    !!(wish.trim() || where.trim()) &&
      !!startDate &&
      nights >= 1 &&
      nights <= 60 &&
      !asking &&
      !refining &&
      !creating,
  );
  /** "Other options" bypasses the form's own validation, so it checks what
   * the request needs: the wish (it has no destination), a date and nights. */
  const canAskMore = $derived(
    !!wish.trim() && !!startDate && nights >= 1 && nights <= 60 && !asking && !refining && !creating,
  );
  const spans = $derived(draft && start ? stopSpans(start, draft.stops) : []);
  const nightsNow = $derived(draft ? totalNights(draft.stops) : 0);

  const colorOf = (i: number) => PLAN_COLORS[i % PLAN_COLORS.length];
  const placed = (p: { lat?: number | null; lon?: number | null }): p is { lat: number; lon: number } =>
    p.lat != null && p.lon != null;

  /** The route on the map: each city numbered in order with its nights, and
   * the line between consecutive ones. Only cities the server placed (its own
   * Photon); with none the map is not shown. */
  const routeCities = $derived<MapCity[]>(
    (draft?.stops ?? []).flatMap((s, i) =>
      placed(s) ? [{ name: s.city, lat: s.lat, lon: s.lon, color: colorOf(i), order: i + 1, nights: s.nights }] : [],
    ),
  );
  const routeLines = $derived.by<MapLine[]>(() => {
    const stops = draft?.stops ?? [];
    const out: MapLine[] = [];
    for (let i = 1; i < stops.length; i++) {
      const a = stops[i - 1];
      const b = stops[i];
      if (placed(a) && placed(b)) {
        out.push({ id: `leg-${i}`, from: [a.lat, a.lon], to: [b.lat, b.lon], color: colorOf(i - 1) });
      }
    }
    return out;
  });
  const routeFocus = $derived<[number, number][]>(routeCities.map((c) => [c.lat, c.lon]));

  /** The destination options as numbered pins, to compare where they are. */
  const optionPoints = $derived<MapPoint[]>(
    options.flatMap((o, i) =>
      placed(o)
        ? [{ id: `option-${i}`, kind: 'item' as const, title: o.where, lat: o.lat, lon: o.lon, active: true, color: colorOf(i), label: String(i + 1) }]
        : [],
    ),
  );
  const optionFocus = $derived<[number, number][]>(optionPoints.map((p) => [p.lat, p.lon]));

  function toggleInterest(key: SuggestInterest) {
    const next = new Set(picked);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    picked = next;
  }

  function message(err: unknown): string {
    const key = ERRORS[(err as Error).message];
    return key ? $t(key) : $t('suggest.error_generic');
  }

  /** No destination: ask for a few that fit the wish first. `more` keeps
   * the ones shown out of the next answer. */
  async function askDestinations(more = false) {
    if (asking || refining || creating || !wish.trim() || !startDate) return;
    asking = true;
    error = null;
    try {
      const r = await suggestionsApi.destinations({
        wish: wish.trim(),
        leaving_from: leavingFrom.trim() || null,
        start_date: startDate,
        nights,
        pace,
        interests: [...picked],
        // The list grows with each "Other options"; the newest 40 are enough.
        exclude: more ? options.map((o) => o.where).slice(-40) : [],
        regions: [...regions],
      });
      // "Other options" adds to the list rather than replacing it: the ones
      // already shown stay to compare against (the server leaves them out).
      if (more) {
        const known = new Set(options.map((o) => o.where.toLocaleLowerCase()));
        options = [...options, ...r.options.filter((o) => !known.has(o.where.toLocaleLowerCase()))];
      } else {
        options = r.options;
      }
      draft = null;
      previous = null;
      suggestionsApi.status().then((s) => (status = s)).catch(() => {});
    } catch (err) {
      error = message(err);
    } finally {
      asking = false;
    }
  }

  /** A destination picked from the options: it becomes "where", and the
   * days are planned for it. */
  /** The options stay until the draft for the one picked arrives, so a
   * failed request leaves them there to pick again. */
  function choose(o: DestinationOption) {
    where = o.where;
    ask();
  }

  async function ask(e?: SubmitEvent) {
    e?.preventDefault();
    if (!canAsk) return;
    if (!where.trim()) {
      await askDestinations();
      return;
    }
    asking = true;
    error = null;
    try {
      // The date asked with, not whatever the field holds once the answer is in.
      const askedStart = startDate;
      draft = await suggestionsApi.tripDraft({
        wish: wish.trim() || null,
        where: where.trim() || null,
        leaving_from: leavingFrom.trim() || null,
        regions: where.trim() ? [] : [...regions],
        start_date: askedStart,
        nights,
        pace,
        interests: [...picked],
      });
      draftStart = askedStart;
      dropped = new Set();
      previous = null;
      options = [];
      if (!draft.stops.length) error = $t('ai_trip.empty');
      // The proposal used one of today's requests: show the count as it is now.
      suggestionsApi.status().then((s) => (status = s)).catch(() => {});
    } catch (err) {
      error = message(err);
    } finally {
      asking = false;
    }
  }

  function setNights(i: number, value: number) {
    if (!draft || !Number.isFinite(value)) return;
    const n = Math.min(60, Math.max(1, Math.round(value)));
    draft.stops[i] = { ...draft.stops[i], nights: n };
  }

  function removeStop(i: number) {
    if (!draft) return;
    draft.stops = draft.stops.filter((_, n) => n !== i);
    // Idea keys are by position: shift the ones after the removed stop.
    const next = new Set<string>();
    for (const key of dropped) {
      const [s, idea] = key.split(':').map(Number);
      if (s < i) next.add(key);
      else if (s > i) next.add(`${s - 1}:${idea}`);
    }
    dropped = next;
  }

  function toggleIdea(stop: number, idea: number) {
    const key = `${stop}:${idea}`;
    const next = new Set(dropped);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    dropped = next;
  }

  /** The draft as it is on screen: ideas left out removed, and an idea on a
   * day a (shortened) stop no longer has moved to its last day. */
  function edited(d: TripDraft): DraftStop[] {
    return d.stops.map((s, si) => ({
      ...s,
      ideas: s.ideas
        .filter((_, ii) => !dropped.has(`${si}:${ii}`))
        .map((idea) => ({ ...idea, day: Math.min(idea.day, s.nights) })),
    }));
  }

  /** "One more day in Lisbon", "swap the museum for a beach": the AI revises
   * the draft as it is on screen, edits included. The version before is kept
   * for one Undo. */
  async function refine(e?: SubmitEvent) {
    e?.preventDefault();
    if (!draft || !change.trim() || refining || asking || creating) return;
    refining = true;
    error = null;
    try {
      const current: TripDraft = { ...draft, stops: edited(draft) };
      const revised = await suggestionsApi.refineDraft({
        draft: current,
        change: change.trim(),
        start_date: start,
        pace,
        interests: [...picked],
      });
      previous = { draft, dropped };
      draft = revised;
      dropped = new Set();
      change = '';
      suggestionsApi.status().then((s) => (status = s)).catch(() => {});
    } catch (err) {
      error = message(err);
    } finally {
      refining = false;
    }
  }

  function undo() {
    if (!previous) return;
    draft = previous.draft;
    dropped = previous.dropped;
    previous = null;
  }

  async function create() {
    if (!draft || !draft.stops.length || creating || refining || asking) return;
    creating = true;
    error = null;
    const stops = edited(draft);
    try {
      const { trip_id } = await suggestionsApi.createFromDraft({
        name: draft.name.trim(),
        summary: draft.summary,
        start_date: start,
        stops,
      });
      push(`/trips/${trip_id}/plan`);
    } catch (err) {
      error = (err as Error).message || $t('suggest.error_generic');
      creating = false;
    }
  }

  function shortDate(iso: string): string {
    const [y, m, d] = iso.split('-').map(Number);
    return new Date(y, m - 1, d).toLocaleDateString($locale ?? 'en', { weekday: 'short', day: 'numeric', month: 'short' });
  }
</script>

<TopNav title={$t('ai_trip.title')} backHref="#/trips/new" />

<div class="main-content ai-trip-page">
  {#if statusLoaded && !status?.available}
    <p class="form-error" data-testid="ai-trip-off">{$t('ai_trip.unavailable')}</p>
  {:else}
    <form class="page-form" onsubmit={ask}>
      <FormSection title={$t('ai_trip.section_where')}>
        <label class="form-field">
          <span class="form-label">{$t('ai_trip.wish')} *</span>
          <textarea
            class="form-input"
            rows="2"
            bind:value={wish}
            maxlength="300"
            placeholder={$t('ai_trip.wish_placeholder')}
            data-testid="ai-trip-wish"
          ></textarea>
        </label>
        <div class="form-row">
          <label class="form-field">
            <span class="form-label">{$t('ai_trip.where')}</span>
            <input
              type="text"
              class="form-input"
              bind:value={where}
              maxlength="200"
              placeholder={$t('ai_trip.where_placeholder')}
              data-testid="ai-trip-where"
            />
          </label>
          <label class="form-field">
            <span class="form-label">{$t('ai_trip.leaving_from')}</span>
            <input
              type="text"
              class="form-input"
              bind:value={leavingFrom}
              maxlength="200"
              placeholder={$t('ai_trip.leaving_from_placeholder')}
            />
          </label>
        </div>
        <span class="form-hint">{$t('ai_trip.where_hint')}</span>
        {#if !where.trim()}
          <div class="form-field">
            <span class="form-label">{$t('ai_trip.regions')}</span>
            <div class="chips" role="group" aria-label={$t('ai_trip.regions')} data-testid="ai-trip-regions">
              {#each REGIONS as r (r.key)}
                <button type="button" class="chip" class:on={regions.has(r.key)} aria-pressed={regions.has(r.key)} onclick={() => toggleRegion(r.key)}>
                  {r.icon} {$t(`ai_trip.region_${r.key}`)}
                </button>
              {/each}
            </div>
            <span class="form-hint">{$t('ai_trip.regions_hint')}</span>
          </div>
        {/if}
        <div class="form-row">
          <label class="form-field">
            <span class="form-label">{$t('ai_trip.start_date')} *</span>
            <input type="date" class="form-input" bind:value={startDate} required data-testid="ai-trip-start" />
          </label>
          <label class="form-field">
            <span class="form-label">{$t('ai_trip.nights')} *</span>
            <input type="number" class="form-input" bind:value={nights} min="1" max="60" required />
          </label>
        </div>
      </FormSection>

      <FormSection title={$t('ai_trip.section_style')}>
        <div class="form-field">
          <span class="form-label">{$t('ai_trip.pace')}</span>
          <div class="chips" role="radiogroup" aria-label={$t('ai_trip.pace')}>
            {#each PACES as p (p.key)}
              <button type="button" class="chip" class:on={pace === p.key} role="radio" aria-checked={pace === p.key} onclick={() => (pace = p.key)}>
                {p.icon} {$t(`ai_trip.pace_${p.key}`)}
              </button>
            {/each}
          </div>
        </div>
        <div class="form-field">
          <span class="form-label">{$t('suggest.interests')}</span>
          <div class="chips" role="group" aria-label={$t('suggest.interests')}>
            {#each INTERESTS as it (it.key)}
              <button type="button" class="chip" class:on={picked.has(it.key)} aria-pressed={picked.has(it.key)} onclick={() => toggleInterest(it.key)}>
                {it.icon} {$t(`suggest.interest_${it.key}`)}
              </button>
            {/each}
          </div>
        </div>
      </FormSection>

      <div class="form-actions">
        {#if status}
          <span class="usage">{$t('suggest.settings_usage', { values: { used: status.used_today, limit: status.daily_limit } })}</span>
        {/if}
        <button type="submit" class="btn btn-primary" disabled={!canAsk} data-testid="ai-trip-ask">
          {asking
            ? $t('ai_trip.thinking')
            : !where.trim()
              ? `✨ ${$t('ai_trip.ask_destinations')}`
              : draft
                ? $t('ai_trip.ask_again')
                : `✨ ${$t('ai_trip.ask')}`}
        </button>
      </div>
    </form>

    {#if error}<p class="form-error" role="alert">{error}</p>{/if}

    {#if options.length && !draft}
      <section class="options" aria-labelledby="options-title" data-testid="ai-trip-options">
        <h2 id="options-title">{$t('ai_trip.options_title')}</h2>
        <ul>
          {#each options as o, oi (o.where)}
            <li class="option" data-testid="ai-trip-option">
              <div>
                <strong><span class="option-n" style="--n-color:{colorOf(oi)}">{oi + 1}</span> {o.where}</strong>
                {#if countryName(o.country_code, $locale)}<span class="country">{countryName(o.country_code, $locale)}</span>{/if}
                {#if o.why}<p>{o.why}</p>{/if}
              </div>
              <button type="button" class="btn btn-primary btn-sm" onclick={() => choose(o)} disabled={asking}>
                {$t('ai_trip.plan_this')}
              </button>
            </li>
          {/each}
        </ul>
        {#if optionPoints.length}
          <div class="draft-map" data-testid="ai-trip-options-map">
            <PlanMap compact cities={[]} points={optionPoints} lines={[]} focus={optionFocus} pointZoom={6} />
          </div>
        {/if}
        <button type="button" class="btn btn-secondary btn-sm" onclick={() => askDestinations(true)} disabled={!canAskMore} data-testid="ai-trip-more-options">
          {$t('ai_trip.more_options')}
        </button>
      </section>
    {/if}

    {#if draft && draft.stops.length && spans.length}
      <section class="draft" aria-labelledby="draft-title" data-testid="ai-trip-draft">
        <label class="form-field">
          <span class="form-label" id="draft-title">{$t('ai_trip.trip_name')}</span>
          <input
            type="text"
            class="form-input draft-name"
            bind:value={draft.name}
            maxlength="120"
            disabled={refining || creating || asking}
          />
        </label>
        {#if draft.summary}<p class="draft-summary">{draft.summary}</p>{/if}
        <p class="draft-total">
          {$t('ai_trip.total', { values: { n: nightsNow } })}
          {#if spans.length}· {shortDate(spans[0].from)} → {shortDate(spans[spans.length - 1].to)}{/if}
        </p>

        <!-- Locked while the AI revises it or the trip is being created: an
             edit made then would be lost when the answer replaces the draft. -->
        <fieldset class="draft-edit" disabled={refining || creating || asking}>
        <ol class="draft-stops">
          {#each draft.stops as stop, si (si)}
            <li class="draft-stop" data-testid="ai-trip-stop">
              <header class="stop-head">
                <div>
                  <h3>{stop.city}</h3>
                  <span class="stop-dates">
                    {#if countryName(stop.country_code, $locale)}<span class="country">{countryName(stop.country_code, $locale)}</span>{' · '}{/if}{shortDate(spans[si].from)} → {shortDate(spans[si].to)}
                  </span>
                </div>
                <label class="stop-nights">
                  <input
                    type="number"
                    class="form-input"
                    min="1"
                    max="60"
                    value={stop.nights}
                    aria-label={$t('ai_trip.nights_in', { values: { city: stop.city } })}
                    onchange={(e) => setNights(si, Number((e.currentTarget as HTMLInputElement).value))}
                  />
                  <span>{$t('ai_trip.nights_short')}</span>
                </label>
                {#if draft.stops.length > 1}
                  <button type="button" class="btn btn-secondary btn-sm" aria-label={$t('ai_trip.remove_city', { values: { city: stop.city } })} onclick={() => removeStop(si)}>✕</button>
                {/if}
              </header>
              {#if stop.why}<p class="stop-why">{stop.why}</p>{/if}
              {#if stop.ideas.length}
                <ul class="ideas">
                  {#each stop.ideas as idea, ii (ii)}
                    {@const out = dropped.has(`${si}:${ii}`)}
                    <li class="idea" class:out>
                      <label>
                        <input type="checkbox" checked={!out} onchange={() => toggleIdea(si, ii)} />
                        <span class="idea-day">{shortDate(ideaDate(spans[si].from, stop.nights, idea.day))}</span>
                        <span class="idea-text">
                          <strong>{idea.title}</strong>
                          {#if idea.why}<span class="idea-why">{idea.why}</span>{/if}
                        </span>
                      </label>
                    </li>
                  {/each}
                </ul>
              {/if}
            </li>
          {/each}
        </ol>
        </fieldset>

        {#if routeCities.length}
          <div class="draft-map" data-testid="ai-trip-route-map">
            <PlanMap compact cities={routeCities} points={[]} lines={routeLines} focus={routeFocus} />
          </div>
        {/if}

        <form class="refine" onsubmit={refine}>
          <label class="form-field">
            <span class="form-label">{$t('ai_trip.change')}</span>
            <textarea
              class="form-input"
              rows="2"
              bind:value={change}
              maxlength="300"
              placeholder={$t('ai_trip.change_placeholder')}
              data-testid="ai-trip-change"
            ></textarea>
          </label>
          <div class="refine-actions">
            {#if previous}
              <button type="button" class="btn btn-secondary btn-sm" onclick={undo} disabled={refining} data-testid="ai-trip-undo">
                ↶ {$t('ai_trip.undo')}
              </button>
            {/if}
            <button type="submit" class="btn btn-secondary btn-sm" disabled={!change.trim() || refining || asking || creating} data-testid="ai-trip-refine">
              {refining ? $t('ai_trip.refining') : `✨ ${$t('ai_trip.refine')}`}
            </button>
          </div>
        </form>

        <p class="form-hint">{$t('ai_trip.disclaimer')}</p>
        <div class="form-actions">
          <button type="button" class="btn btn-primary" onclick={create} disabled={creating || asking || refining} data-testid="ai-trip-create">
            {creating ? $t('ai_trip.creating') : $t('ai_trip.create')}
          </button>
        </div>
      </section>
    {/if}
  {/if}
</div>

<style>
  /* One column for the form, the options and the draft: the shared form
   * style caps at 560px, which left the draft wider than the form above it. */
  .ai-trip-page {
    max-width: 760px;
    margin: 0 auto;
  }
  .ai-trip-page :global(.page-form) {
    max-width: none;
    padding-left: 0;
    padding-right: 0;
  }
  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }
  /* Neutral pills, as in the suggestions panel: a choice, not a status. */
  .chip {
    font: inherit;
    font-size: 0.85rem;
    padding: 5px 12px;
    border-radius: 999px;
    border: 1px solid var(--border);
    background: transparent;
    color: var(--text-primary);
    cursor: pointer;
  }
  .chip.on {
    border-color: var(--text-primary);
    background: var(--bg-subtle);
    font-weight: 600;
  }
  .usage {
    margin-right: auto;
    color: var(--text-muted);
    font-size: 0.8rem;
    align-self: center;
  }
  .draft {
    margin-top: var(--space-lg);
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }
  .draft-name {
    font-family: var(--font-display);
    font-size: 1.3rem;
  }
  .draft-summary {
    margin: 0;
    color: var(--text-secondary);
  }
  .draft-total {
    margin: 0;
    font-size: 0.9rem;
    color: var(--text-muted);
  }
  .options {
    margin-top: var(--space-lg);
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
    align-items: flex-start;
  }
  .options h2 {
    margin: 0;
    font-family: var(--font-display);
    font-size: 1.2rem;
  }
  .options ul {
    list-style: none;
    margin: 0;
    padding: 0;
    width: 100%;
    display: flex;
    flex-direction: column;
    gap: var(--space-sm);
  }
  .option {
    display: flex;
    align-items: center;
    gap: var(--space-md);
    padding: var(--space-md);
    border: 1px solid var(--border);
    border-radius: var(--radius-md, 8px);
  }
  .option > div {
    flex: 1;
    min-width: 0;
  }
  .option p {
    margin: 4px 0 0;
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .draft-edit {
    border: 0;
    margin: 0;
    padding: 0;
    min-width: 0;
  }
  .draft-edit:disabled {
    opacity: 0.6;
  }
  .refine {
    display: flex;
    flex-direction: column;
    gap: var(--space-xs, 6px);
    padding: var(--space-md);
    border: 1px dashed var(--border-strong);
    border-radius: var(--radius-md, 8px);
  }
  .refine-actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-sm);
  }
  .draft-stops {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: var(--space-md);
  }
  .draft-stop {
    border: 1px solid var(--border);
    border-radius: var(--radius-md, 8px);
    padding: var(--space-md);
  }
  .stop-head {
    display: flex;
    align-items: center;
    gap: var(--space-sm);
  }
  .stop-head > div {
    flex: 1;
    min-width: 0;
  }
  .stop-head h3 {
    margin: 0;
    font-family: var(--font-display);
    font-size: 1.15rem;
  }
  .draft-map {
    width: 100%;
    border-radius: var(--radius-md, 8px);
    overflow: hidden;
    border: 1px solid var(--border);
  }
  .country {
    color: var(--text-secondary);
  }
  .option .country {
    display: block;
    font-size: 0.85rem;
  }
  .option-n {
    display: inline-grid;
    place-items: center;
    width: 1.4rem;
    height: 1.4rem;
    border-radius: 50%;
    background: var(--n-color);
    color: #1b1b1b;
    font-size: 0.75rem;
    margin-right: 4px;
  }
  .stop-dates {
    font-size: 0.8rem;
    color: var(--text-muted);
  }
  .stop-nights {
    display: flex;
    align-items: center;
    gap: 4px;
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  .stop-nights input {
    width: 4.2rem;
  }
  .stop-why {
    margin: var(--space-xs, 6px) 0 0;
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .ideas {
    list-style: none;
    margin: var(--space-sm) 0 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .idea label {
    display: flex;
    gap: var(--space-sm);
    align-items: baseline;
    cursor: pointer;
  }
  .idea.out .idea-text {
    opacity: 0.45;
    text-decoration: line-through;
  }
  .idea-day {
    flex: 0 0 6.5rem;
    font-size: 0.8rem;
    color: var(--text-muted);
  }
  .idea-text {
    display: flex;
    flex-direction: column;
    min-width: 0;
  }
  .idea-why {
    font-size: 0.85rem;
    color: var(--text-secondary);
  }
  @media (max-width: 520px) {
    .idea-day {
      flex-basis: 4.8rem;
    }
  }
</style>
