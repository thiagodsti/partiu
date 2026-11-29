import { describe, it, expect } from 'vitest';
import { countryName } from './countries';

describe('countryName', () => {
  it('names a country in the reader\'s language', () => {
    expect(countryName('PT', 'en')).toBe('Portugal');
    expect(countryName('de', 'pt-BR')).toBe('Alemanha');
  });

  it('gives nothing for no code or a bad one', () => {
    expect(countryName(null, 'en')).toBe('');
    expect(countryName('XYZ', 'en')).toBe('');
    expect(countryName('QQ', 'en')).toBe('');
    expect(countryName('ZZ', 'en')).toBe('');
  });
});
