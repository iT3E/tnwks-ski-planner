// Where a person starts. It stays in this browser, under the name that the old
// page used, and nothing here writes it to a log.
import type { Start } from "./api.ts";

const KEY = "ski.starts";
export const MAX_STARTS = 6;
export const LIMIT = { min: 60, max: 480, step: 15, first: 180 };

const good = (s: unknown): s is Start => {
  const x = s as Start | null;
  return (
    typeof x === "object" &&
    x !== null &&
    Number.isFinite(x.lat) &&
    Number.isFinite(x.lon) &&
    Number.isFinite(x.limit_min)
  );
};

export function readStarts(): Start[] {
  try {
    const list: unknown = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(list) ? list.filter(good).slice(0, MAX_STARTS) : [];
  } catch {
    return [];
  }
}

export function writeStarts(starts: Start[]): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(starts));
  } catch {
    // A private window can refuse. The page works until it closes.
  }
}

/** Two decimals are about half a mile: enough for a drive, less than an address. */
export const startFrom = (
  place: { name: string; lat: number; lon: number },
  limit_min: number,
): Start => ({
  name: place.name,
  lat: Math.round(place.lat * 100) / 100,
  lon: Math.round(place.lon * 100) / 100,
  limit_min,
});
