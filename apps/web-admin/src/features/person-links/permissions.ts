import type { Capabilities } from '../projects/api';
import { canOperate } from '../projects/permissions';

export const canReadLinks = (caps: Capabilities) => canOperate(caps, 'hr.view_people') && canOperate(caps, 'integration.view_sync');
export const canPreviewLinks = (caps: Capabilities) => canReadLinks(caps) && canOperate(caps, 'integration.preview_sync');
export const canConfirmLinks = (caps: Capabilities) => canPreviewLinks(caps) && canOperate(caps, 'integration.manage_mapping') && canOperate(caps, 'hr.edit_person');
