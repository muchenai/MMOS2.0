/** Browser-only synthetic fixture; production routes never import this entry. */
import { createRoot } from 'react-dom/client';
import { AppProviders } from '../../app/AppProviders';
import ProjectGroupSettings from '../../features/project-groups/ProjectGroupSettings';
import { ProjectPricingSettings } from '../../features/operations/ProjectPricingSettings';
import { EMPTY_CAPABILITIES } from '../../features/projects/permissions';

const query = new URLSearchParams(window.location.search);
const capabilities = { ...EMPTY_CAPABILITIES, operations: { 'annotation.view_project_output': true, 'annotation.configure_output_person_types': !query.has('readonly') } };
createRoot(document.getElementById('root')!).render(<AppProviders><main style={{ padding: 16, minWidth: 0 }}>{query.has('pricing') ? <ProjectPricingSettings projectId={3} navigate={() => {}} /> : <ProjectGroupSettings capabilities={capabilities} />}</main></AppProviders>);
