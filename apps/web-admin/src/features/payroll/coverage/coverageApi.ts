import type { components } from '@mmos/api-client';
import { erpApi } from '../../../shared/api/client';
import { result } from '../../projects/api';

type S = components['schemas'];
export type CoverageKind = 'FUND' | 'LIABILITY';
export type PersonRow = Omit<S['CoveragePersonOut'], 'display_state' | 'incidents'> &
  Partial<Pick<S['CoveragePersonOut'], 'display_state' | 'incidents'>>;
export type Desk = Omit<S['CoverageWorkspaceOut'], 'profiles' | 'rule_config' | 'all_entities' | 'companies'> &
  Partial<Pick<S['CoverageWorkspaceOut'], 'rule_config' | 'all_entities' | 'companies'>> & {
    profiles: PersonRow[];
  };
export type TaskRow = S['CoverageTaskOut'];
export type BillRow = S['CoverageBillOut'];
export type Proposal = S['CoveragePrecheckOut'];
export type BillInput = S['CoverageBillStageIn'];

function key(idempotency_key: string) { return { query: { idempotency_key } }; }
function multipart(file: File) {
  return { body: { file: file.name }, bodySerializer: () => { const form = new FormData(); form.append('file', file); return form; } };
}

export const coverageApi = {
  desk: (kind: CoverageKind, month: string, offset: number, signal: AbortSignal, person_id?: number): Promise<Desk> => result(erpApi.GET('/api/v1/payroll/coverage/workspace', {params:{query:{kind,month,person_id,offset,limit:50}},signal,cache:'no-store'})),
  precheck: (kind: CoverageKind) => result(erpApi.GET('/api/v1/payroll/coverage/precheck',{params:{query:{kind}},cache:'no-store'})),
  generate: (k:string,body:S['CoverageGenerateIn']) => result(erpApi.POST('/api/v1/payroll/coverage/generate',{params:key(k),body})),
  config: (k:string,body:S['CoverageRuleConfigIn']) => result(erpApi.POST('/api/v1/payroll/coverage/config',{params:key(k),body})),
  profile: (k:string,body:S['CoverageProfileIn']) => result(erpApi.POST('/api/v1/payroll/coverage/profile',{params:key(k),body})),
  incidentNote: (k:string,body:S['CoverageIncidentIn']) => result(erpApi.POST('/api/v1/payroll/coverage/incident-note',{params:key(k),body})),
  incidentFile: (k:string,data:S['CoverageIncidentIn'],file:File) => result(erpApi.POST('/api/v1/payroll/coverage/incident-file',{params:{query:{...data,idempotency_key:k}},...multipart(file)})),
  request: (k:string,body:S['CoverageRequestIn']) => result(erpApi.POST('/api/v1/payroll/coverage/request',{params:key(k),body})),
  submit: (k:string,body:S['CoverageSubmitIn']) => result(erpApi.POST('/api/v1/payroll/coverage/submit',{params:key(k),body})),
  receipt: (k:string,body:S['CoverageReceiptIn']) => result(erpApi.POST('/api/v1/payroll/coverage/receipt',{params:key(k),body})),
  evidence: (k:string,data:S['CoverageSubmitIn'],file:File) => result(erpApi.POST('/api/v1/payroll/coverage/evidence',{params:{query:{...data,idempotency_key:k}},...multipart(file)})),
  billStage: (k:string,body:BillInput) => result(erpApi.POST('/api/v1/payroll/coverage/bill-stage',{params:key(k),body})),
  billImport: (k:string,data:S['CoverageBillImportIn'],file:File) => result(erpApi.POST('/api/v1/payroll/coverage/bill-import',{params:{query:{...data,idempotency_key:k}},...multipart(file)})),
  billConfirm: (k:string,body:S['CoverageBillConfirmIn']) => result(erpApi.POST('/api/v1/payroll/coverage/bill-confirm',{params:key(k),body})),
  export: (k:string,body:S['CoverageExportIn']) => result(erpApi.POST('/api/v1/payroll/coverage/export',{params:key(k),body})),
  retry: (k:string,body:S['CoverageRetryIn']) => result(erpApi.POST('/api/v1/payroll/coverage/retry',{params:key(k),body})),
};

export function downloadChanges(kind:CoverageKind,month:string,content:string) {
  const url=URL.createObjectURL(new Blob([content],{type:'text/csv;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download=`${kind==='FUND'?'公积金':'责任险'}增减员-${month}.csv`;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
