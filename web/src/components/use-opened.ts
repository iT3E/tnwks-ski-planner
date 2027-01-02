import { useCallback, useEffect, useState } from "react";
import { DETAILS, homeAddress } from "@/lib/home";

/** A part of the address, so that the back button of a phone closes what a tap opened. */
function useHash<T>(read: () => T, write: (next: T) => string): [T, (next: T) => void] {
  const [value, setValue] = useState(read);
  useEffect(() => {
    const change = () => setValue(read());
    addEventListener("popstate", change);
    addEventListener("hashchange", change);
    return () => {
      removeEventListener("popstate", change);
      removeEventListener("hashchange", change);
    };
  }, [read]);
  const open = useCallback(
    (next: T) => {
      setValue(next);
      if (next === read()) return;
      history.pushState(null, "", write(next));
      // Each part of the page that reads the address has to hear of it.
      dispatchEvent(new PopStateEvent("popstate"));
    },
    [read, write],
  );
  return [value, open];
}

const after = (key: string) => () =>
  location.hash.startsWith(key) ? location.hash.slice(key.length) : null;
const RESORT = "#resort=";
const PLACE = "#place=";
const readResort = after(RESORT);
const readPlace = after(PLACE);
const readDetails = () => location.hash === DETAILS;
const writeResort = (id: string | null) => (id ? RESORT + id : homeAddress());
const writePlace = (id: string | null) => (id ? PLACE + id : homeAddress());
const writeDetails = (on: boolean) => (on ? DETAILS : homeAddress());

/** The resort that a person opened on the page with the details. The address never holds a
 * start. */
export const useOpened = () => useHash<string | null>(readResort, writeResort);
/** The place that a person chose on the one screen. */
export const useChosen = () => useHash<string | null>(readPlace, writePlace);
/** The page with all details of a day. */
export const useDetails = () => useHash<boolean>(readDetails, writeDetails);
