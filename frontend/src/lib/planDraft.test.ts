import { describe, it, expect } from 'vitest';
import { parseItemDraft } from './planDraft';

describe('parseItemDraft', () => {
  it('reads a leading time', () => {
    expect(parseItemDraft('07:20 Muralha')).toEqual({ time: '07:20', title: 'Muralha' });
    expect(parseItemDraft('7h20 Muralha')).toEqual({ time: '07:20', title: 'Muralha' });
  });

  it('leaves anything else as the title', () => {
    expect(parseItemDraft('  Templo do Céu ')).toEqual({ time: null, title: 'Templo do Céu' });
    expect(parseItemDraft('25:00 Festa')).toEqual({ time: null, title: '25:00 Festa' });
    expect(parseItemDraft('18:30')).toEqual({ time: null, title: '18:30' });
  });
});
