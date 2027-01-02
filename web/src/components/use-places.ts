import { useCallback, useEffect, useState } from "react";
import { homeAddress } from "@/lib/home";
import { type PlacesData, readPlaces } from "@/lib/places";

const KEY = "#places";
const AGAIN_MS = 15 * 60_000;
const read = () => location.hash === KEY;

/** The backcountry places, or null when there is no list or no answer. */
export function usePlaces(): PlacesData | null {
  const [data, setData] = useState<PlacesData | null>(null);
  useEffect(() => {
    const stop = new AbortController();
    const load = () => readPlaces(stop.signal).then(setData, () => {});
    void load();
    const again = setInterval(() => document.hidden || void load(), AGAIN_MS);
    return () => {
      stop.abort();
      clearInterval(again);
    };
  }, []);
  return data;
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
    history.pushState(null, "", next ? KEY : homeAddress());
    setOn(next);
  }, []);
  return [on, open];
}
