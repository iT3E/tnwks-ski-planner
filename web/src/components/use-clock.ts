import { useEffect, useState } from "react";
import type { Summary } from "@/lib/api";
import { summaryTimes } from "@/lib/words";

/**
 * The time, exact at each moment when a summary ends or a rating comes or goes. The clock
 * of the page looks once a minute, and a timer to the moment would stop while the device
 * sleeps, so this looks each second.
 */
export function useClock(summaries: (Summary | null | undefined)[], now: number): number {
  const times = JSON.stringify([...new Set(summaries.flatMap(summaryTimes))]);
  const [passed, setPassed] = useState(0);
  useEffect(() => {
    const all = JSON.parse(times) as number[];
    if (!all.length) return;
    const look = () => setPassed(Math.max(0, ...all.filter((at) => at <= Date.now())));
    look();
    const clock = setInterval(look, 1000);
    document.addEventListener("visibilitychange", look);
    window.addEventListener("pageshow", look);
    return () => {
      clearInterval(clock);
      document.removeEventListener("visibilitychange", look);
      window.removeEventListener("pageshow", look);
    };
  }, [times]);
  return Math.max(now, passed);
}
