/** What was typed into a "new item" box, on the planner and on the trip
 * page's day cards alike: "07:20 Muralha" (or "7h20 Muralha") sets the time,
 * everything else is the title. */
export function parseItemDraft(raw: string): { title: string; time: string | null } {
  const m = raw.trim().match(/^(\d{1,2})[:h](\d{2})\s+(.+)$/);
  if (m && Number(m[1]) < 24 && Number(m[2]) < 60) {
    return { time: `${m[1].padStart(2, '0')}:${m[2]}`, title: m[3] };
  }
  return { time: null, title: raw.trim() };
}
