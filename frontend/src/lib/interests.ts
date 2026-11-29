/**
 * The interests the AI is asked to follow, with their icons — one list for
 * the planner's suggestions panel and the plan-a-trip page, so the two never
 * show the same choice two ways.
 */
import type { SuggestInterest, TripPace, TripRegion } from '../api/types';

export const INTERESTS: { key: SuggestInterest; icon: string }[] = [
  { key: 'sights', icon: '📸' },
  { key: 'food', icon: '🍽' },
  { key: 'museums', icon: '🏛' },
  { key: 'nature', icon: '🌳' },
  { key: 'nightlife', icon: '🌙' },
  { key: 'kids', icon: '👶' },
  { key: 'budget', icon: '💸' },
];

export const PACES: { key: TripPace; icon: string }[] = [
  { key: 'relaxed', icon: '🌴' },
  { key: 'normal', icon: '🚶' },
  { key: 'packed', icon: '🏃' },
];

/** Continents to choose a destination in, when none is named. Central
 * America and the Caribbean are one choice, as people pick them. */
export const REGIONS: { key: TripRegion; icon: string }[] = [
  { key: 'europe', icon: '🏰' },
  { key: 'africa', icon: '🦁' },
  { key: 'north_america', icon: '🗽' },
  { key: 'central_america_caribbean', icon: '🏝' },
  { key: 'south_america', icon: '🌎' },
  { key: 'asia', icon: '🏯' },
  { key: 'oceania', icon: '🦘' },
];
