/**
 * Formats a relative date. Second sentence.
 * @param d the date
 */
export function formatRelative(d: Date, now?: Date): string { return ""; }

/** Arrow-function export. */
export const toSlug = (s: string): string => s.toLowerCase();

/** Function-expression export. */
export const parse = function (raw: string): Date { return new Date(raw); };

/** Not a function: constants are not cataloged. */
export const MAX_DAYS = 30;

/** Overloaded: one entry. */
export function pad(n: number): string;
export function pad(s: string): string;
export function pad(x: number | string): string { return String(x); }

/** Generic identity. */
export async function* stream<T>(items: T[]): AsyncGenerator<T> { yield* items; }

/** REST client for cards. */
export const cardApi = {
  /** Fetches one card. */
  get: (id: number): Promise<Card> => http.get(`/cards/${id}`),
  /** Lists every card; a getter-looking name that must not be trimmed. */
  getAll: () => http.get("/cards"),
  update(id: number, patch: Partial<Card>) { return http.patch(`/cards/${id}`, patch); },
  "delete": async (id: number) => http.delete(`/cards/${id}`),
  _raw: () => http,
  baseUrl: "/cards",
} as const;

/** Data only: not cataloged. */
export const LEVELS = { low: 1, high: 2 };
