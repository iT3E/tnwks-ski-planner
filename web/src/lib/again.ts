export const READ_AGAIN_MS = 10 * 60 * 1000;
/** A read that takes longer has failed. Without this, one that hangs stops all others. */
export const GIVE_UP_MS = 20_000;
const FIRST_WAIT_MS = 60_000;
/** Between two reads because of an end. Many ends close together are one read. */
const END_WAIT_MS = 10_000;
/** The clock of the server can be this much behind the one of the device. */
const BEHIND_MS = 2 * 60_000;

export interface Tries {
  /** When the last read that worked came, and when the last one started. */
  read: number;
  tried: number;
  /** The failed reads since then. */
  fails: number;
  /** The answers in a row that were over when they came. */
  overs: number;
  busy: boolean;
}

const backoff = (count: number) => Math.min(READ_AGAIN_MS, FIRST_WAIT_MS * 2 ** (count - 1));
/** This answer was over when it came, by so little that the next one can be better. */
export const cameOver = (ends: number[], read: number) =>
  ends.some((end) => end <= read && end > read - BEHIND_MS);

/**
 * Is it time to read the results again? When the last answer is over 10 minutes old, or when
 * one of its ends has come: with one rating over, the others need a new answer. A failed read
 * does not make the results new. After each failed read in a row the wait doubles, up to the
 * normal 10 minutes.
 */
export function due(tries: Tries, now: number, ends: number[] = []): boolean {
  if (tries.busy) return false;
  const since = now - tries.tried;
  const waited = (ms: number) => since < 0 || since >= ms;
  if (tries.fails && !waited(backoff(tries.fails))) return false;
  // A clock that went back makes the time negative. Then nobody knows the age, so read.
  const age = now - tries.read;
  if (age < 0 || age > READ_AGAIN_MS) return true;
  if (ends.some((end) => end <= now && end > tries.read)) return waited(END_WAIT_MS);
  if (!cameOver(ends, tries.read)) return false;
  return waited(tries.overs > 1 ? backoff(tries.overs - 1) : END_WAIT_MS);
}
