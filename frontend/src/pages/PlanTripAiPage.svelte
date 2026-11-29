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
  import type { DraftStop, SuggestInterest, SuggestionsStatus, TripDraft, TripPace } from '../api/types';
  import TopNav from '../components/TopNav.svelte';
  import FormSection from '../components/FormSection.svelte';
  import { t, locale } from '../lib/i18n';
  import { ideaDate, stopSpans, totalNights } from '../lib/tripDraft';

  const INTERESTS: SuggestInterest[] = ['sights', 'food', 'museums', 'nature', 'nightlife', 'kids', 'budget'];
  const PACES: TripPace[] = ['relaxed', 'normal', 'packed'];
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
  let startDate = $state('');
  let nights = $state(7);
  let pace = $state<TripPace>('normal');
  let picked = $state(new Set<SuggestInterest>());
  let wish = $state('');

  let draft = $state<TripDraft | null>(null);
  /** The first day the draft was asked for. The field can be changed (or
   * cleared) afterwards: a real date moves the draft, anything else keeps it. */
  let draftStart = $state('');
  const start = $derived(/^\d{4}-\d{2}-\d{2}$/.test(startDate) ? startDate : draftStart);
  /** Ideas left out of the trip, by stop index and idea index. */
  let dropped = $state(new Set<string>());
  let asking = $state(false);
  let creating = $state(false);
  let error = $state<string | null>(null);

  const canAsk = $derived(!!where.trim() && !!startDate && nights >= 1 && nights <= 60 && !asking);
  const spans = $derived(draft && start ? stopSpans(start, draft.stops) : []);
  const nightsNow = $derived(draft ? totalNights(draft.stops) : 0);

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

  async function ask(e?: SubmitEvent) {
    e?.preventDefault();
    if (!canAsk) return;
    asking = true;
    error = null;
    try {
      // The date asked with, not whatever the field holds once the answer is in.
      const askedStart = startDate;
      draft = await suggestionsApi.tripDraft({
        where: where.trim(),
        start_date: askedStart,
        nights,
        pace,
        interests: [...picked],
        wish: wish.trim() || null,
      });
      draftStart = askedStart;
      dropped = new Set();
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

  async function create() {
    if (!draft || !draft.stops.length || creating) return;
    creating = true;
    error = null;
    const stops: DraftStop[] = draft.stops.map((s, si) => ({
      ...s,
      ideas: s.ideas
        .filter((_, ii) => !dropped.has(`${si}:${ii}`))
        // An idea on a day the (shortened) stop no longer has moves to its last.
        .map((idea) => ({ ...idea, day: Math.min(idea.day, s.nights) })),
    }));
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
          <span class="form-label">{$t('ai_trip.where')} *</span>
          <input
            type="text"
            class="form-input"
            bind:value={where}
            maxlength="200"
            placeholder={$t('ai_trip.where_placeholder')}
            data-testid="ai-trip-where"
            required
          />
        </label>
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
            {#each PACES as p (p)}
              <button type="button" class="chip" class:on={pace === p} role="radio" aria-checked={pace === p} onclick={() => (pace = p)}>
                {$t(`ai_trip.pace_${p}`)}
              </button>
            {/each}
          </div>
        </div>
        <div class="form-field">
          <span class="form-label">{$t('suggest.interests')}</span>
          <div class="chips" role="group" aria-label={$t('suggest.interests')}>
            {#each INTERESTS as key (key)}
              <button type="button" class="chip" class:on={picked.has(key)} aria-pressed={picked.has(key)} onclick={() => toggleInterest(key)}>
                {$t(`suggest.interest_${key}`)}
              </button>
            {/each}
          </div>
        </div>
        <label class="form-field">
          <span class="form-label">{$t('ai_trip.wish')}</span>
          <textarea class="form-input" rows="2" bind:value={wish} maxlength="300" placeholder={$t('ai_trip.wish_placeholder')}></textarea>
        </label>
      </FormSection>

      <div class="form-actions">
        {#if status}
          <span class="usage">{$t('suggest.settings_usage', { values: { used: status.used_today, limit: status.daily_limit } })}</span>
        {/if}
        <button type="submit" class="btn btn-primary" disabled={!canAsk} data-testid="ai-trip-ask">
          {asking ? $t('ai_trip.thinking') : draft ? $t('ai_trip.ask_again') : `✨ ${$t('ai_trip.ask')}`}
        </button>
      </div>
    </form>

    {#if error}<p class="form-error" role="alert">{error}</p>{/if}

    {#if draft && draft.stops.length && spans.length}
      <section class="draft" aria-labelledby="draft-title" data-testid="ai-trip-draft">
        <label class="form-field">
          <span class="form-label" id="draft-title">{$t('ai_trip.trip_name')}</span>
          <input type="text" class="form-input draft-name" bind:value={draft.name} maxlength="120" />
        </label>
        {#if draft.summary}<p class="draft-summary">{draft.summary}</p>{/if}
        <p class="draft-total" class:off={nightsNow !== nights}>
          {$t('ai_trip.total', { values: { n: nightsNow } })}
          {#if spans.length}· {shortDate(spans[0].from)} → {shortDate(spans[spans.length - 1].to)}{/if}
        </p>

        <ol class="draft-stops">
          {#each draft.stops as stop, si (si)}
            <li class="draft-stop" data-testid="ai-trip-stop">
              <header class="stop-head">
                <div>
                  <h3>{stop.city}</h3>
                  <span class="stop-dates">{shortDate(spans[si].from)} → {shortDate(spans[si].to)}</span>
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

        <p class="form-hint">{$t('ai_trip.disclaimer')}</p>
        <div class="form-actions">
          <button type="button" class="btn btn-primary" onclick={create} disabled={creating || asking} data-testid="ai-trip-create">
            {creating ? $t('ai_trip.creating') : $t('ai_trip.create')}
          </button>
        </div>
      </section>
    {/if}
  {/if}
</div>

<style>
  .ai-trip-page {
    max-width: 760px;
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
  .draft-total.off {
    color: var(--warning-text);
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
