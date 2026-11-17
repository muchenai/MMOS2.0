import { describe, expect, it, vi } from 'vitest';
import { manifest, parseCommand, validateParams } from '../src/commands.js';
import { shortcut } from '../src/shortcuts.js';

it('parses schema booleans nullable IDs and enum restrictions', () => {
  const spec = { command_id: 'test.read', scope: 'test:read', cli_path: ['test', 'read'], operation_revision: '1', pagination_mode: 'none', input_schema: { properties: { outstanding_only: {type:'boolean'}, project_id: {anyOf:[{type:'integer', exclusiveMinimum:0},{type:'null'}]}, tab: {type:'string', enum:['PENDING']} } } };
  manifest.commands.push(spec);
  try {
    expect(parseCommand(['test','read','--outstanding-only','--project-id','3','--tab','PENDING']).params).toEqual({outstanding_only:true,project_id:3,tab:'PENDING'});
    expect(() => validateParams('test.read',{outstanding_only:'true'})).toThrow();
    expect(() => validateParams('test.read',{tab:'OTHER'})).toThrow();
    validateParams('test.read',{project_id:null});
  } finally { manifest.commands.pop(); }
});

describe('bounded read shortcuts', () => {
  it('refuses child queries when the project cannot be read', async () => {
    const query = vi.fn().mockRejectedValue({exitCode:4});
    await expect(shortcut('project', {id:3}, query)).rejects.toEqual({exitCode:4});
    expect(query).toHaveBeenCalledTimes(1);
  });
  it('marks subproject trial not applicable and preserves partial sections', async () => {
    const query = vi.fn(async (id:string) => {
      if (id==='project.get') return {project_id:3,project_type:'SUBPROJECT',non_applicable_stages:['TRIAL'],version:7};
      if (id==='quotation.context') throw {exitCode:4};
      return {count:0,items:[],has_more:false};
    });
    const output = await shortcut('project',{id:3},query);
    expect(output.partial).toBe(true);
    expect(output.parts.trial.status).toBe('not_applicable');
    expect(output.parts.quotation.status).toBe('forbidden');
    expect(output.parts.project.version).toBe(7);
  });
});
it('resolves enum references and every union branch from the generated manifest', () => {
  expect(parseCommand(['trial', 'list', '--status', 'SUCCEEDED']).params.status).toBe('SUCCEEDED');
  expect(parseCommand(['project', 'summary', '--status', 'SUBMITTED']).params.status).toBe('SUBMITTED');
  expect(parseCommand(['quotation', 'list', '--stage', 'ACTIONABLE']).params.stage).toBe('ACTIONABLE');
  expect(() => parseCommand(['trial', 'list', '--status', 'UNKNOWN'])).toThrow();
});
