/** An in-memory CacheStorage for unit tests: keys are path + query. */
export function installFakeCaches() {
  const stores = new Map<string, Map<string, Response>>();
  const keyOf = (req: RequestInfo | URL) => {
    const url = new URL(typeof req === 'string' ? req : req instanceof URL ? req.href : req.url, 'http://localhost');
    return url.pathname + url.search;
  };
  const open = async (name: string) => {
    if (!stores.has(name)) stores.set(name, new Map());
    const store = stores.get(name)!;
    return {
      match: async (req: RequestInfo | URL) => store.get(keyOf(req))?.clone(),
      put: async (req: RequestInfo | URL, res: Response) => void store.set(keyOf(req), res.clone()),
      delete: async (req: RequestInfo | URL) => store.delete(keyOf(req)),
      keys: async () => [...store.keys()].map((k) => new Request(`http://localhost${k}`)),
    } as unknown as Cache;
  };
  const fake = { open, keys: async () => [...stores.keys()], delete: async (n: string) => stores.delete(n) };
  (globalThis as unknown as { caches: unknown }).caches = fake;
  return { stores, paths: (name: string) => [...(stores.get(name)?.keys() ?? [])].sort() };
}
