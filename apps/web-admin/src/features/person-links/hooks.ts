import { useEffect } from 'react';
import { ApiError } from '../projects/api';
import { useMutation, useResource } from '../projects/useResource';
import { LINK_ACCESS_LOST } from './api';

export function notifyLinkAccessLost(error: Error) {
  if (error instanceof ApiError && [401, 403, 404].includes(error.status)) window.dispatchEvent(new CustomEvent(LINK_ACCESS_LOST, { detail: error }));
}

// Notify only errors accepted by the resource's generation/abort checks. Raw
// transport errors may belong to a closed dialog or superseded person/page.
export function usePersonLinkResource<T>(loader: (signal: AbortSignal) => Promise<T>, { notifyDenied = true, ...options }: NonNullable<Parameters<typeof useResource>[1]> & { notifyDenied?: boolean } = {}) {
  const state = useResource(loader, options);
  useEffect(() => { if (notifyDenied && state.error) notifyLinkAccessLost(state.error); }, [notifyDenied, state.error]);
  return state;
}

// useMutation calls onDenied only while its owning view is still active.
export function usePersonLinkMutation() { return useMutation(notifyLinkAccessLost); }
