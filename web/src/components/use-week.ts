import { useCallback, useEffect, useState } from "react";
import { GIVE_UP_MS } from "@/lib/again";
import { askCall } from "@/lib/api";
import type { Planner } from "@/lib/planner";
import type { Calls } from "@/lib/week";

/** The call of the server for each day. One day after the other, because the server takes
 * only a few questions at the same time. */
export function useWeek(plan: Planner): [Calls, () => void] {
  const { data, starts, call } = plan;
  const [turn, setTurn] = useState(0);
  const [week, setWeek] = useState<{ key: string | null; calls: Calls }>({ key: null, calls: {} });
  const dates = data?.days.map((d) => d.date).join() ?? "";
  const key =
    data && starts.length
      ? JSON.stringify([data.run_at, dates, starts.map((s) => [s.lat, s.lon, s.limit_min]), turn])
      : null;
  useEffect(() => {
    if (!key) return;
    const stop = new AbortController();
    setWeek({ key, calls: {} });
    const ask = async () => {
      for (const date of dates.split(",")) {
        // One answer that never comes must not hold the later days.
        const one = new AbortController();
        const end = () => one.abort();
        stop.signal.addEventListener("abort", end);
        const late = setTimeout(end, GIVE_UP_MS);
        const answer = await askCall(date, starts, one.signal).catch(() => null);
        clearTimeout(late);
        stop.signal.removeEventListener("abort", end);
        if (stop.signal.aborted) return;
        setWeek((old) => (old.key === key ? { key, calls: { ...old.calls, [date]: answer } } : old));
      }
    };
    void ask();
    return () => stop.abort();
    // The key holds the days and the starts.
  }, [key]);
  const again = useCallback(() => setTurn((t) => t + 1), []);
  const calls: Calls = key !== null && week.key === key ? { ...week.calls } : {};
  // The chosen day has its own question, which can be there first.
  if (call && !plan.busy) calls[call.date] ??= call;
  return [calls, again];
}
