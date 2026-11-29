/**
 * A country's name from its ISO code, in the reader's language
 * ("PT" → "Portugal" / "Portugal", "DE" → "Germany" / "Alemanha").
 * `Intl.DisplayNames` is built in, so there is no table to keep; a code it
 * cannot resolve (or none) gives an empty string rather than the bare code.
 */
const cache = new Map<string, Intl.DisplayNames | null>();

export function countryName(code: string | null | undefined, locale: string | null | undefined): string {
  // ZZ is CLDR's "Unknown Region", not a country.
  if (!code || !/^[A-Za-z]{2}$/.test(code) || code.toUpperCase() === 'ZZ') return '';
  const lang = locale || 'en';
  if (!cache.has(lang)) {
    try {
      cache.set(lang, new Intl.DisplayNames([lang], { type: 'region', fallback: 'none' }));
    } catch {
      cache.set(lang, null);
    }
  }
  const upper = code.toUpperCase();
  const name = cache.get(lang)?.of(upper);
  return name && name !== upper ? name : '';
}
