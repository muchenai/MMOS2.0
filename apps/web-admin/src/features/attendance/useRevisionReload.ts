import { useEffect, useRef } from "react";

/** Reloads when the caller's revision changes after mount, never on the first render. */
export function useRevisionReload(revision: number, reload: () => void) {
  const seen = useRef(revision);
  useEffect(() => {
    if (seen.current === revision) return;
    seen.current = revision;
    reload();
  }, [revision, reload]);
}
