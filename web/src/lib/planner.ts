import { useCallback, useEffect, useRef, useState } from "react";
import { askCall, type Call, readResults, type Results, type Start } from "./api.ts";
import { readStarts, writeStarts } from "./starts.ts";

const READ_AGAIN_MS = 10 * 60 * 1000;

export interface Planner {
  data: Results | null;
  /** The first read failed, and there is nothing to show. */
  failed: boolean;
  day: string | null;
  setDay(day: string): void;
  starts: Start[];
  setStarts(starts: Start[]): void;
  call: Call | null;
  busy: boolean;
  /** The server gave no call for this question. */
  noAnswer: boolean;
  now: number;
  retry(): void;
}

export function usePlanner(): Planner {
  const [data, setData] = useState<Results | null>(null);
  const [failed, setFailed] = useState(false);
  const [day, setDay] = useState<string | null>(null);
  const [starts, keepStarts] = useState<Start[]>(readStarts);
  const [answer, setAnswer] = useState<{ question: string; call: Call | null } | null>(null);
  const [now, setNow] = useState(Date.now);
  const [turn, setTurn] = useState(0);
  const answers = useRef(new Map<string, Call>());
  const lastRead = useRef(0);

  const read = useCallback(async (signal?: AbortSignal) => {
    try {
      const next = await readResults(signal);
      lastRead.current = Date.now();
      setData(next);
      setFailed(false);
      setDay((old) =>
        next.days.some((d) => d.date === old) ? old : (next.days[0]?.date ?? null),
      );
    } catch {
      // The numbers of before stay, and their age is on the page.
      if (!signal?.aborted) setFailed(true);
    }
    setNow(Date.now());
  }, []);

  useEffect(() => {
    const stop = new AbortController();
    void read(stop.signal);
    return () => stop.abort();
  }, [read, turn]);

  // A phone can keep the page open for days, so it reads again when it wakes.
  useEffect(() => {
    const wake = () => {
      setNow(Date.now());
      if (!document.hidden && Date.now() - lastRead.current > READ_AGAIN_MS) void read();
    };
    const clock = setInterval(() => setNow(Date.now()), 60_000);
    document.addEventListener("visibilitychange", wake);
    return () => {
      clearInterval(clock);
      document.removeEventListener("visibilitychange", wake);
    };
  }, [read]);

  const run = data?.run_at;
  const question =
    run && day && starts.length
      ? JSON.stringify([run, day, starts.map((s) => [s.lat, s.lon, s.limit_min]), turn])
      : null;
  useEffect(() => {
    if (!question || !day) return;
    const known = answers.current.get(question);
    if (known) {
      setAnswer({ question, call: known });
      return;
    }
    const stop = new AbortController();
    askCall(day, starts, stop.signal).then(
      (call) => {
        // An answer with no drives is not worth to keep: the router can come back.
        if (call.reason !== "drives_not_known") answers.current.set(question, call);
        setAnswer({ question, call });
      },
      () => {
        if (!stop.signal.aborted) setAnswer({ question, call: null });
      },
    );
    return () => stop.abort();
    // The question holds the day and the starts.
  }, [question]);

  const current = question !== null && answer?.question === question;
  return {
    data,
    failed: failed && !data,
    day,
    setDay,
    starts,
    setStarts: useCallback((next: Start[]) => {
      writeStarts(next);
      keepStarts(next);
    }, []),
    // The answer of before stays on the page, a bit pale, until the new one is
    // there. An answer for another day would be wrong, so that one goes away.
    call: question && answer?.call && (current || answer.call.date === day) ? answer.call : null,
    busy: question !== null && !current,
    noAnswer: current && answer?.call === null,
    now,
    retry: useCallback(() => setTurn((t) => t + 1), []),
  };
}
