/** Format a Date as YYYY-MM-DD using its <b>local</b> date components. Not UTC. */
export function toLocalDateStr(d: Date): string {
  return d.toISOString().slice(0, 10);
}

/**
 * A server timestamp as the account screens show it.
 * @param iso ISO-8601 text
 */
export const formatDateTime = (iso: string): string => new Date(iso).toLocaleString();

export const parseDay = <T,>(s: string) => s as unknown as T;

function notExported(): void {}

/** Day names, Monday first. */
export const DAY_NAMES = ["Mon", "Tue"];

/** Units a duration can be shown in. */
export type DurationUnit = "day" | "week";

export interface DateRange {
  start: Date;
  end: Date;
}

/** How a range is rounded for display. */
export enum Rounding { Down, Nearest }
