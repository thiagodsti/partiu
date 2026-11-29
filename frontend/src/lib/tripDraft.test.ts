import { describe, it, expect } from 'vitest';
import { addDays, ideaDate, stopSpans, totalNights } from './tripDraft';

describe('tripDraft', () => {
  it('each stop starts the day the previous one ends', () => {
    expect(stopSpans('2027-05-10', [{ nights: 3 }, { nights: 2 }])).toEqual([
      { from: '2027-05-10', to: '2027-05-13' },
      { from: '2027-05-13', to: '2027-05-15' },
    ]);
  });

  it('crosses months and leap days', () => {
    expect(addDays('2028-02-28', 1)).toBe('2028-02-29');
    expect(addDays('2027-01-30', 3)).toBe('2027-02-02');
  });

  it('counts the nights', () => {
    expect(totalNights([{ nights: 3 }, { nights: 2 }])).toBe(5);
  });

  it('an idea lands on its day, never past the last night', () => {
    expect(ideaDate('2027-05-10', 3, 1)).toBe('2027-05-10');
    expect(ideaDate('2027-05-10', 3, 3)).toBe('2027-05-12');
    expect(ideaDate('2027-05-10', 3, 9)).toBe('2027-05-12');
  });
});
