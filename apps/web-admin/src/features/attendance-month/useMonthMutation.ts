import { useEffect, useRef } from "react";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";

/** Permission events invalidate callbacks from requests made with older authority. */
export function useMonthMutation(onDenied?: (error: Error) => void) {
  const authority = useRef(0);
  const mutation = useMutation(onDenied);
  useEffect(() => {
    const changed = () => {
      authority.current++;
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, changed);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, changed);
  }, []);
  function run<T>(work: () => Promise<T>, success: (data: T) => void) {
    const revision = authority.current;
    return mutation.run(work, (data) => {
      if (revision === authority.current) success(data);
    });
  }
  return { ...mutation, run };
}
