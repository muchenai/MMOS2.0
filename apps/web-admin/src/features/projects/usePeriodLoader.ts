import { useEffect, useMemo } from 'react';
import { PERMISSIONS_CHANGED_EVENT } from './permissions';

function periodLoader<T>(fetch: (signal: AbortSignal) => Promise<T>) {
  let current: { controller: AbortController; result: Promise<T> } | undefined;
  return {
    load() {
      if (!current) {
        const controller = new AbortController();
        const result = fetch(controller.signal).catch(error => {
          if (current?.controller === controller) current = undefined;
          throw error;
        });
        current = { controller, result };
      }
      return current.result;
    },
    clear() {
      current?.controller.abort();
      current = undefined;
    },
  };
}

/** The project period owns the request. Closing a person's dialog only detaches that reader. */
export function usePeriodLoader<T>(fetch: (signal: AbortSignal) => Promise<T>) {
  const period = useMemo(() => periodLoader(fetch), [fetch]);
  useEffect(() => {
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, period.clear);
    return () => {
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, period.clear);
      period.clear();
    };
  }, [period]);
  return period.load;
}
