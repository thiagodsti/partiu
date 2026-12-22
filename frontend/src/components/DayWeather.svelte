<script lang="ts">
  /** One day's forecast on the Today screen: "🌧️ Rain · 26° / 20° · 💧 85%". */
  import type { WeatherDay } from '../api/client';
  import { describeWeather } from '../lib/weather';
  import { t } from '../lib/i18n';

  interface Props {
    day: WeatherDay;
    testid?: string;
    /** The place's name, on a travel day's two lines. */
    place?: string;
  }
  const { day, testid = 'day-weather', place }: Props = $props();
  const look = $derived(describeWeather(day.code));
</script>

<p class="day-weather" data-testid={testid}>
  {#if place}<span class="day-weather-place">{place}</span>{/if}
  <span class="day-weather-icon" aria-hidden="true">{look.icon}</span>
  <span>{$t(`weather.${look.key}`)}</span>
  <span class="day-weather-temp" aria-label={$t('weather.temps', { values: { max: day.max_c, min: day.min_c } })}
    >{day.max_c}° / {day.min_c}°</span
  >
  {#if day.rain_chance != null && day.rain_chance > 0}
    <span title={$t('weather.rain_chance')}>💧 {day.rain_chance}%</span>
  {/if}
</p>

<style>
  .day-weather {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0 var(--space-sm);
    margin: 0;
    color: var(--text-secondary);
    font-size: 0.9rem;
  }
  .day-weather-place {
    color: var(--text);
    font-weight: 600;
  }
  .day-weather-icon {
    font-size: 1.2rem;
  }
  .day-weather-temp {
    font-family: var(--font-display);
    font-size: 1rem;
    color: var(--text);
  }
</style>
