import { expect, it, vi } from 'vitest';
import { manifest, parseCommand, mergePayload, validateParams, invocationPayload } from '../src/commands.js';
import { Session } from '../src/auth/session.js';
import { CredentialStore } from '../src/auth/credentials.js';
import { HttpClient } from '../src/runtime/http.js';

it('accepts write key flags and preserves PATCH null zero and false', () => {
  const parsed = parseCommand(['requirement', 'update', '--id', '1', '--idempotency-key', 'patch-1', '--data', '-']);
  expect(mergePayload(parsed, {version:1, source_text:null, accepts_part_time:false})).toEqual({id:1, version:1, source_text:null, accepts_part_time:false});
});
it('supports lookup without an execution id and explicit scopes', () => {
  expect(parseCommand(['operation', 'result', '--command-id', 'requirement.create', '--idempotency-key', 'create-1']).path).toEqual(['operation', 'result']);
  expect(parseCommand(['auth', 'login', '--scopes', 'requirement:read,requirement:write']).flags.scopes).toBe('requirement:read,requirement:write');
});
it('validates nested write schemas while preserving decimal strings', () => {
  const spec = manifest.commands.find(item => item.command_id === 'quotation.create')!;
  expect(() => validateParams(spec.command_id, {project_id:1, idempotency_key:'quote-1', unit_price:1.2})).toThrow();
  expect(() => parseCommand(['requirement', 'submit', '--id', '1', '--version', '1', '--idempotency-key', 'submit-1'])).not.toThrow();
});
it('constructs identical friendly and call envelopes and rejects flag JSON key conflicts', () => {
  const args = ['--id', '1', '--version', '1', '--idempotency-key', 'update-1'];
  const friendly = parseCommand(['requirement', 'update', ...args]);
  const call = parseCommand(['call', 'requirement.update', ...args]);
  expect(invocationPayload(friendly, friendly.params)).toEqual(invocationPayload(call, call.params));
  expect(invocationPayload(call, call.params)).toEqual({params:{id:1,version:1},operation_revision:'1',idempotency_key:'update-1'});
  const claim = parseCommand(['requirement', 'claim', '--id','1','--version','1','--idempotency-key','claim-1','--data','-']);
  expect(() => mergePayload(claim, {idempotency_key:'claim-2'})).toThrow();
  expect(invocationPayload(claim, claim.params).params.idempotency_key).toBe('claim-1');
});
it('validates arrays and nested references and rejects unknown nested fields', () => {
  validateParams('application.update', {id:1,version:1,pa_ids:[1,2]});
  expect(() => validateParams('application.update', {id:1,version:1,pa_ids:['1']})).toThrow();
  const spec = {command_id:'test.nested', scope:'test:read',cli_path:['test','nested'],operation_revision:'1',pagination_mode:'none',input_schema:{properties:{rows:{type:'array',items:{$ref:'#/$defs/Row'}}},$defs:{Row:{type:'object',properties:{amount:{type:'string'}},required:['amount'],additionalProperties:false}}}};
  manifest.commands.push(spec);
  try {
    validateParams('test.nested',{rows:[{amount:'9007199254740993.01'}]});
    expect(() => validateParams('test.nested',{rows:[{amount:1}]})).toThrow();
    expect(() => validateParams('test.nested',{rows:[{amount:'1',extra:true}]})).toThrow();
  } finally {manifest.commands.pop();}
});
it('requests every enabled CLI scope by default and keeps explicit grants narrow', async () => {
  const store = {lock: async (action: () => Promise<unknown>) => action(), load:async () => null, save:vi.fn()} as unknown as CredentialStore;
  const request = vi.fn().mockResolvedValue({ok:true,data:{id:'request',device_secret:'secret',instance_id:'instance',verification_code:'code',verification_uri:'/cli/authorize',expires_at:'2099-01-01',interval:2}});
  const session = new Session({origin:'http://localhost',request} as unknown as HttpClient,store);
  await session.login();
  const enabled = new Set(manifest.commands.filter(item => item.availability === 'available').map(item => item.scope));
  const requested: string[] = request.mock.calls[0][1].scopes;
  expect(requested).toEqual(expect.arrayContaining([
    'project:read', 'requirement:write', 'iam:authorization:preview', 'iam:authorization:write',
  ]));
  expect(requested).toHaveLength(enabled.size);
  expect(new Set(requested)).toEqual(enabled);
  await session.login(['requirement:read','requirement:write']);
  expect(request.mock.calls[1][1].scopes).toEqual(['requirement:read','requirement:write']);
  await session.login(['project:read']);
  expect(request.mock.calls[2][1].scopes).toEqual(['project:read']);
  await expect(session.login([])).rejects.toMatchObject({code:'INVALID_SCOPE'});
  await expect(session.login([' '])).rejects.toMatchObject({code:'INVALID_SCOPE'});
  await expect(session.login(['unknown:write'])).rejects.toMatchObject({code:'INVALID_SCOPE'});
  expect(request).toHaveBeenCalledTimes(3);
});
it('returns unknown outcome after a write transport loss and never retries', async () => {
  const fetcher = vi.spyOn(globalThis, 'fetch').mockRejectedValue(new Error('connection lost'));
  try {
    await expect(new HttpClient('http://localhost').request('/api/v1/assistant/commands/requirement.create/invoke',{params:{},idempotency_key:'first',operation_revision:'1'})).rejects.toMatchObject({code:'EXECUTION_OUTCOME_UNKNOWN',exitCode:6});
    expect(fetcher).toHaveBeenCalledTimes(1);
  } finally {fetcher.mockRestore();}
});

it('parses structured friendly flags according to their schema', () => {
  expect(parseCommand(['application','update','--id','1','--version','2','--pa-ids','[1,2]']).params).toEqual({id:1,version:2,pa_ids:[1,2]});
});

it('merges identical structured flags and JSON without treating array identity as a conflict', () => {
  const parsed = parseCommand(['application','update','--id','1','--version','2','--pa-ids','[1,2]','--data','-']);
  expect(mergePayload(parsed,{pa_ids:[1,2]})).toEqual({id:1,version:2,pa_ids:[1,2]});
  expect(() => mergePayload(parsed,{pa_ids:[2]})).toThrow();
});
