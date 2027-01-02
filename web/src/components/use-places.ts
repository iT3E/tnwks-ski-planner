import { useCallback, useEffect, useState } from "react";
import { type PlacesData, readPlaces } from "@/lib/places";

const KEY = "#places";
const AGAIN_MS = 15 * 60_000;
const read = () => location.hash === KEY;

export interface PlacesRead {
  /** Null when there is no list, or none came yet. The state says which. */
  places: PlacesData | null;
  state: "loading" | "failed" | "read";
  retry(): void;
}
/** The backcountry places. A failed read is never the same as an empty list. */
export function usePlaces(): PlacesRead {
  const [places, setPlaces] = useState<PlacesData | null>(null);
  const [state, setState] = useState<PlacesRead["state"]>("loading");
  const [turn, setTurn] = useState(0);
  useEffect(() => {
    const stop = new AbortController();
    const load = () =>
      readPlaces(stop.signal).then(
        (data) => {
          setPlaces(data);
          setState("read");
        },
        () => stop.signal.aborted || setState("failed"),
      );
    void load();
    const again = setInterval(() => document.hidden || void load(), AGAIN_MS);
    return () => {
      stop.abort();
      clearInterval(again);
    };
  }, [turn]);
  const retry = useCallback(() => {
    setState("loading");
    setTurn((n) => n + 1);
  }, []);
  return { places, state, retry };
}

/** The screen is in the address, so that the back button of a phone closes it. */
export function usePlacesOpen(): [boolean, (on: boolean) => void] {
  const [on, setOn] = useState(read);
  useEffect(() => {
    const change = () => setOn(read());
    addEventListener("popstate", change);
    addEventListener("hashchange", change);
    return () => {
      removeEventListener("popstate", change);
      removeEventListener("hashchange", change);
    };
  }, []);
  const open = useCallback((next: boolean) => {
    if (next === read()) return;
    history.pushState(null, "", next ? KEY : location.pathname + location.search);
    setOn(next);
  }, []);
  return [on, open];
}
