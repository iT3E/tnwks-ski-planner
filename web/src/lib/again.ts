export const READ_AGAIN_MS = 10 * 60 * 1000;
/** A read that takes longer has failed. Without this, one that hangs stops all others. */
export const GIVE_UP_MS = 20_000;
/** A bit under the minute of the clock, so that the next look is not too early. */
const FIRST_WAIT_MS = 55_000;

export interface Tries {
  /** When the last read that worked came, and when the last one started. */
  read: number;
  tried: number;
  /** The failed reads since then. */
  fails: number;
  busy: boolean;
}

/**
 * Is it time to read the results again? A failed read does not make them new. After each
 * failed read in a row the wait doubles, up to the normal 10 minutes.
 */
export function due(tries: Tries, now: number): boolean {
  if (tries.busy) return false;
  // A clock that went back makes the time negative. Then nobody knows the age, so read.
  const age = now - tries.read;
  if (age >= 0 && age <= READ_AGAIN_MS) return false;
  const wait = tries.fails && Math.min(READ_AGAIN_MS, FIRST_WAIT_MS * 2 ** (tries.fails - 1));
  const since = now - tries.tried;
  return since < 0 || since >= wait;
}
