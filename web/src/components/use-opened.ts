import { useCallback, useEffect, useState } from "react";

const KEY = "#resort=";
const read = () => (location.hash.startsWith(KEY) ? location.hash.slice(KEY.length) : null);

/** The resort that a person opened. It is in the address, so that the back button
 * of a phone closes it. The address never holds a start. */
export function useOpened(): [string | null, (id: string | null) => void] {
  const [id, setId] = useState(read);
  useEffect(() => {
    const change = () => setId(read());
    addEventListener("popstate", change);
    addEventListener("hashchange", change);
    return () => {
      removeEventListener("popstate", change);
      removeEventListener("hashchange", change);
    };
  }, []);
  const open = useCallback((next: string | null) => {
    if (next === read()) return;
    history.pushState(null, "", next ? KEY + next : location.pathname + location.search);
    setId(next);
  }, []);
  return [id, open];
}
