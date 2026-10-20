import { useEffect, useState, type ReactNode } from 'react';
import { ApiError } from '../projects/api';
import { PERMISSIONS_CHANGED_EVENT } from '../projects/permissions';
import { ResourceState } from '../projects/ResourceState';
import { LINK_ACCESS_LOST } from './api';

// Unmount protected state immediately; resource/mutation cleanup invalidates late responses.
export function PersonLinkBoundary({ children }: { children: ReactNode }) {
  const [error, setError] = useState<Error>();
  const [generation, setGeneration] = useState(0);
  useEffect(() => {
    const revoke = (event: Event) => setError(event instanceof CustomEvent ? event.detail as Error : new ApiError(403, '权限已变化，请重新读取。'));
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, revoke);
    window.addEventListener(LINK_ACCESS_LOST, revoke);
    return () => { window.removeEventListener(PERMISSIONS_CHANGED_EVENT, revoke); window.removeEventListener(LINK_ACCESS_LOST, revoke); };
  }, []);
  return error ? <ResourceState error={error} reload={() => { setError(undefined); setGeneration(value => value + 1); }} /> : <div key={generation}>{children}</div>;
}
