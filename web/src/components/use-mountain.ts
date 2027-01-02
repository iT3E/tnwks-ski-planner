import { useEffect, useState } from "react";
import { load, type Mountain } from "@/scene/pack";

export type MapState =
  | { state: "loading" | "none" | "failed"; id: string | null }
  | { state: "ready"; id: string; land: Mountain };

const kept = new Map<string, Mountain>();

/** The map of a resort, or of a spot when "from" has its folder. "none" says that we have no
 * map data for it. Another "turn" is another try after a fault. */
export function useMountain(id: string | null, from?: string, turn = 0): MapState {
  const [map, setMap] = useState<MapState>({ state: "loading", id });
  useEffect(() => {
    if (!id) return;
    const key = (from ?? "") + id;
    const known = kept.get(key);
    if (known) {
      setMap({ state: "ready", id, land: known });
      return;
    }
    const stop = new AbortController();
    setMap({ state: "loading", id });
    load(id, stop.signal, from).then(
      (land) => {
        if (!land) return setMap({ state: "none", id });
        kept.set(key, land);
        setMap({ state: "ready", id, land });
      },
      () => {
        if (!stop.signal.aborted) setMap({ state: "failed", id });
      },
    );
    return () => stop.abort();
  }, [id, from, turn]);
  return map.id === id ? map : { state: "loading", id };
}
