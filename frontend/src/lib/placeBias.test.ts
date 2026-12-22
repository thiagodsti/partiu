import { describe, it, expect } from 'vitest';
import type { TripStay } from '../api/types';
import { dayBias } from './placeBias';

const stay = (name: string, inDate: string, outDate: string, lat: number | null, lon: number | null) =>
  ({ place: { name, lat, lon }, check_in_date: inDate, check_out_date: outDate }) as unknown as TripStay;

const BEIJING = { lat: 39.9, lon: 116.4 };
const XIAN = { lat: 34.26, lon: 108.94 };

describe('dayBias', () => {
  it('looks first in the city slept in that day', () => {
    const stays = [stay('Hotel Xi\'an', '2027-03-27', '2027-03-28', 34.25, 108.92)];
    expect(dayBias('2027-03-27', [XIAN, BEIJING], stays)).toEqual(XIAN);
  });

  it('then at the night\'s hotel, then the morning\'s check-out', () => {
    const stays = [
      stay('Beijing hotel', '2027-03-24', '2027-03-27', 39.93, 116.38),
      stay('No pin', '2027-03-27', '2027-03-28', null, null),
    ];
    expect(dayBias('2027-03-25', [], stays)).toEqual({ lat: 39.93, lon: 116.38 });
    expect(dayBias('2027-03-27', [{ lat: null, lon: null }], stays)).toEqual({ lat: 39.93, lon: 116.38 });
  });

  it('then a place already on the day, then the fallback', () => {
    expect(dayBias('2027-03-25', [], [], [{ lat: null, lon: null }, BEIJING])).toEqual(BEIJING);
    expect(dayBias('2027-03-25', [], [], [], XIAN)).toEqual(XIAN);
    expect(dayBias(null, [BEIJING], [], [], XIAN)).toEqual(XIAN);
    expect(dayBias('2027-03-25', [], [])).toBeNull();
  });
});
