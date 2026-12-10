import { expect, it, vi } from 'vitest';
import { parseCommand } from '../src/commands.js';
import { HttpClient } from '../src/runtime/http.js';
import { result } from '../src/runtime/output.js';

it('parses plan without an execution key and execute with only id and key', () => {
  expect(parseCommand(['operation','plan','--command-id','requirement.unpublish','--data','-'])).toMatchObject({id:'requirement.unpublish'});
  expect(parseCommand(['operation','get','--id','11111111-1111-1111-1111-111111111111']).path).toEqual(['operation','get']);
  expect(parseCommand(['operation','execute','--id','11111111-1111-1111-1111-111111111111','--idempotency-key','original']).flags['idempotency-key']).toBe('original');
});
it('uses explicit execution context for plans execute and checks response command', async () => {
  const fetcher = vi.spyOn(globalThis,'fetch').mockResolvedValue(Response.json({...result({}),command:'another.command'}));
  try {
    await expect(new HttpClient('http://localhost').request('/api/v1/assistant/plans/id/execute',{idempotency_key:'original'},undefined,{executionContext:{commandId:'requirement.unpublish',idempotencyKey:'original'}})).rejects.toMatchObject({code:'EXECUTION_OUTCOME_UNKNOWN',exitCode:6});
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally { fetcher.mockRestore(); }
});

it.each([
  ['requirement','unpublish','--id','1','--version','1'],
  ['call','requirement.unpublish','--id','1','--version','1'],
])('sensitive invocation %j needs Session confirmation before profiles or key', async (...args) => {
  const { execFile } = await import('node:child_process');
  const { promisify } = await import('node:util');
  const { fileURLToPath } = await import('node:url');
  const run = promisify(execFile);
  const entry = fileURLToPath(new URL('../dist/main.js', import.meta.url));
  try { await run(process.execPath,[entry,...args],{env:{...process.env,MMOS_CLI_HOME:'Z:/missing-profile'}}); throw new Error('expected exit'); }
  catch(error) {
    const child = error as {code:number;stdout:string;stderr:string};
    expect(child.code).toBe(10);
    expect(child.stderr).toBe('');
    expect(JSON.parse(child.stdout).error).toMatchObject({code:'CONFIRMATION_REQUIRED',hint:expect.stringContaining('operation plan')});
  }
});

const executionOptions = { executionContext: { commandId: 'requirement.unpublish', idempotencyKey: 'original-plan-key' } };
it.each([
  ['redirect', () => new Response(null, {status:302})],
  ['timeout', () => { throw new DOMException('timeout','TimeoutError'); }],
  ['5xx JSON', () => Response.json({...result(null),ok:false,error:{code:'SERVER_ERROR',type:'server',retryable:false,hint:'failed'}},{status:500})],
  ['missing body', () => new Response(null)],
  ['missing data', () => Response.json({ok:true,command:'requirement.unpublish',meta:result(null).meta})],
  ['null data', () => Response.json({...result(null),command:'requirement.unpublish'})],
  ['truncated JSON', () => new Response('{"ok":true,')],
  ['invalid JSON', () => new Response('<html>')],
  ['oversized JSON', () => new Response(' '.repeat(10_000_001))],
  ['invalid envelope', () => Response.json({ok:true,data:{}})],
  ['broken stream', () => new Response(new ReadableStream({start(controller){controller.error(new Error('lost'));}}))],
] as const)('plan execute %s is unknown and never automatically repeated', async (_, response) => {
  const fetcher=vi.spyOn(globalThis,'fetch').mockImplementation(async()=>response());
  try {
    await expect(new HttpClient('http://localhost').request('/api/v1/assistant/plans/id/execute',{idempotency_key:'original-plan-key'},undefined,executionOptions)).rejects.toMatchObject({code:'EXECUTION_OUTCOME_UNKNOWN',exitCode:6,message:expect.stringContaining('operation result --command-id requirement.unpublish --idempotency-key original-plan-key')});
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally {fetcher.mockRestore();}
});
it.each([[401,'AUTHENTICATION_REQUIRED',3],[403,'SCOPE_DENIED',4],[409,'PLAN_NOT_CONFIRMED',5],[410,'PLAN_EXPIRED',2],[409,'CONFIRMATION_REQUIRED',10]] as const)('preserves trusted execute %s rejection',async(status,code,exitCode)=>{
  const envelope={...result(null),ok:false,error:{code,type:'domain',retryable:false,hint:'拒绝'}};
  const fetcher=vi.spyOn(globalThis,'fetch').mockResolvedValue(Response.json(envelope,{status}));
  try {await expect(new HttpClient('http://localhost').request('/api/v1/assistant/plans/id/execute',{},undefined,executionOptions)).rejects.toMatchObject({code,exitCode,envelope});}
  finally {fetcher.mockRestore();}
});

it('retains a server unknown response request id while adding original recovery identity', async () => {
  const envelope={...result(null),ok:false,error:{type:'domain',code:'EXECUTION_OUTCOME_UNKNOWN',retryable:false,hint:'lock timeout'}};
  const fetcher=vi.spyOn(globalThis,'fetch').mockResolvedValue(Response.json(envelope,{status:409}));
  try {
    await expect(new HttpClient('http://localhost').request('/api/v1/assistant/plans/id/execute',{},undefined,executionOptions)).rejects.toMatchObject({code:'EXECUTION_OUTCOME_UNKNOWN',exitCode:6,envelope:{meta:envelope.meta,error:{hint:expect.stringContaining('operation result --command-id requirement.unpublish --idempotency-key original-plan-key')}}});
  } finally {fetcher.mockRestore();}
});

it.each(['application','quotation','acceptance'])('requires independent approval scopes for both %s decisions', async kind => {
  const { commandSpec } = await import('../src/commands.js');
  const approve = commandSpec(`approval.${kind}.approve`);
  const returned = commandSpec(`approval.${kind}.return`);
  expect(approve.scope).not.toBe(returned.scope);
  expect(approve.confirmation_mode).toBe('session');
  expect(returned.confirmation_mode).toBe('session');
});
