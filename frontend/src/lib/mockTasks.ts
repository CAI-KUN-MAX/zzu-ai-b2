import { getStorageScope } from "./jobMatchStorage";

// Cache just the mock request inputs. Never store file contents or a real API response.
export function mockTasks<T>(name: string, tabOnly = false) {
  const cache = new Map<string, Record<string, T>>();
  const key = () => `offer.mock.${name}.${getStorageScope()}`;
  const storage = () => (tabOnly ? sessionStorage : localStorage);
  function read() {
    const existing = cache.get(key());
    if (existing) return existing;
    try {
      const value = JSON.parse(storage().getItem(key()) ?? "{}");
      if (value && typeof value === "object") return value as Record<string, T>;
    } catch {
      /* In-memory operations are still available. */
    }
    return {};
  }
  return {
    get(id: string) {
      return read()[id];
    },
    set(id: string, value: T) {
      const entries = Object.entries(read())
        .filter(([task]) => task !== id)
        .slice(tabOnly ? -2 : -23);
      const updated = { ...Object.fromEntries(entries), [id]: value };
      cache.set(key(), updated);
      try {
        storage().setItem(key(), JSON.stringify(updated));
      } catch {
        /* Storage is optional. */
      }
    },
  };
}
