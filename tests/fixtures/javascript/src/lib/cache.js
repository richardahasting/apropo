/**
 * A tiny LRU cache. Evicts the least recently used entry.
 */
export class LruCache {
  /** Creates a cache holding at most `limit` entries. */
  constructor(limit) { this.limit = limit; }

  /**
   * Returns the cached value, or undefined.
   * @param {string} key
   * @returns {*}
   */
  get(key) { return undefined; }

  /** Stores a value. */
  set(key, value) {}

  /**
   * Rebalances internal state.
   * @private
   */
  rebalance() {}

  #evict() {}

  _debug() {}

  get size() { return 0; }

  /** Builds a cache from entries. */
  static from(entries, limit = 100) { return new LruCache(limit); }
}

/** Memoizes a one-argument function. */
export const memoize = (fn) => (x) => fn(x);

/** Single-parameter arrow without parentheses. */
export const double = x => x * 2;

/**
 * Internal helper hidden by JSDoc.
 * @internal
 */
export function hiddenHelper() {}

/** Default export by name. */
function debounce(fn, ms) { return fn; }

export default debounce;
