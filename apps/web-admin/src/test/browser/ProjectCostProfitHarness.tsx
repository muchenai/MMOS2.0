/** Isolated browser fixture; never imported by production routes. */
import { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import { ProjectCostProfit } from '../../features/projects/ProjectCostProfit';

export function Harness() {
  const [path, setPath] = useState('');
  return <AppProviders><main style={{ padding: 16, minWidth: 0 }}><ProjectCostProfit projectId={3} navigate={setPath} /><output aria-label="跳转目标">{path}</output></main></AppProviders>;
}
createRoot(document.getElementById('root')!).render(<Harness />);
