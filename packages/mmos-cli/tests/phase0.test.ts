import { createServer } from 'node:http';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, describe, expect, it } from 'vitest';
import {
  expandRequestedScopes,
  filterManifest,
  listScopes,
  manifest,
  parseCommand,
} from '../src/commands.js';
import { downloadFile } from '../src/runtime/download.js';
import { uploadCommand } from '../src/runtime/upload.js';
import { result } from '../src/runtime/output.js';

const tempDirs: string[] = [];
afterEach(async () => {
  await Promise.all(tempDirs.splice(0).map(dir => rm(dir, { recursive: true, force: true })));
});

describe('Phase 0 scalable command parser and scope presets', () => {
  it('isolates flag types per command so identical flag names never collide across domains', () => {
    const boolSpec = {
      command_id: 'alpha.check',
      domain: 'hr',
      group: 'hr',
      scope: 'hr:read',
      cli_path: ['alpha', 'check'],
      operation_revision: '1',
      pagination_mode: 'none',
      input_schema: { properties: { mode: { type: 'boolean' } } },
    };
    const strSpec = {
      command_id: 'beta.check',
      domain: 'organization',
      group: 'organization',
      scope: 'org:read',
      cli_path: ['beta', 'check'],
      operation_revision: '1',
      pagination_mode: 'none',
      input_schema: { properties: { mode: { type: 'string', enum: ['STRICT', 'DRAFT'] } } },
    };
    manifest.commands.push(boolSpec, strSpec);
    try {
      expect(parseCommand(['alpha', 'check', '--mode']).params).toEqual({ mode: true });
      expect(parseCommand(['alpha', 'check', '--mode', 'false']).params).toEqual({ mode: false });
      expect(parseCommand(['beta', 'check', '--mode', 'STRICT']).params).toEqual({ mode: 'STRICT' });
      expect(() => parseCommand(['beta', 'check', '--mode'])).toThrow();
    } finally {
      manifest.commands.splice(manifest.commands.length - 2, 2);
    }
  });

  it('expands domain scope presets into explicit scopes and rejects unknown presets', () => {
    const projectReads = expandRequestedScopes(['project:read-all']);
    expect(projectReads).toContain('project:read');
    expect(projectReads).toContain('requirement:read');
    expect(projectReads.every(scope => scope.endsWith(':read'))).toBe(true);

    const combined = expandRequestedScopes(['project:read-all', 'file:read', 'project:read']);
    expect(new Set(combined).size).toBe(combined.length);
    expect(combined).toContain('file:read');

    const allReads = expandRequestedScopes(['all:read']);
    expect(allReads.length).toBeGreaterThanOrEqual(9);
    expect(() => expandRequestedScopes(['nonexistent:read-all'])).toThrow();
  });

  it('在可用权限目录为空时拒绝默认登录，显式范围仍按命令校验', () => {
    const scopes = manifest.scopes;
    try {
      manifest.scopes = [];
      expect(() => expandRequestedScopes()).toThrowError(expect.objectContaining({ code: 'INVALID_SCOPE' }));
      expect(expandRequestedScopes(['project:read'])).toEqual(['project:read']);
    } finally {
      manifest.scopes = scopes;
    }
  });

  it('filters schema by domain, search keyword, and compact list mode', () => {
    const approvalOnly = filterManifest({ domain: 'approval', list: true });
    expect('items' in approvalOnly && approvalOnly.items.length).toBeGreaterThan(0);
    if ('items' in approvalOnly) {
      expect(approvalOnly.items.every(item => item.domain === 'approval')).toBe(true);
    }

    const searched = filterManifest({ search: 'quotation', list: true });
    if ('items' in searched) {
      expect(searched.items.some(item => item.command_id === 'quotation.get')).toBe(true);
    }

    const scopeListing = listScopes('approval');
    expect(scopeListing.scopes.every(item => item.domain === 'approval')).toBe(true);
    expect(parseCommand(['schema', '--domain', 'approval', '--list']).flags).toMatchObject({
      domain: 'approval',
      list: true,
    });
    expect(parseCommand(['scopes', 'list', '--domain', 'project']).flags).toMatchObject({
      domain: 'project',
    });
    expect(parseCommand(['capabilities', '--domain', 'approval']).flags).toMatchObject({
      domain: 'approval',
    });
  });

  it('supports generic POST download and generic multipart upload transports', async () => {
    const dir = await mkdtemp(join(tmpdir(), 'mmos-phase0-'));
    tempDirs.push(dir);
    let downloadRequest: { method?: string; url?: string; body: string } | undefined;
    let uploadRequest: { method?: string; url?: string; body: string } | undefined;
    const server = createServer(async (request, response) => {
      const chunks: Buffer[] = [];
      for await (const chunk of request) chunks.push(chunk as Buffer);
      const body = Buffer.concat(chunks).toString('utf8');
      if (request.url === '/api/v1/assistant/commands/hr.contract.export/download') {
        downloadRequest = { method: request.method, url: request.url, body };
        response.writeHead(200, { 'Content-Type': 'application/zip' });
        response.end('PK-zip-bytes');
        return;
      }
      if (request.url === '/api/v1/assistant/commands/bank.import.preview/upload') {
        uploadRequest = { method: request.method, url: request.url, body };
        response.writeHead(200, { 'Content-Type': 'application/json' });
        response.end(JSON.stringify(result({ batch_id: 7, row_count: 3 })));
        return;
      }
      response.writeHead(404);
      response.end();
    });
    await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
    const origin = `http://127.0.0.1:${(server.address() as { port: number }).port}`;
    try {
      const outPath = join(dir, 'contracts.zip');
      const dl = await downloadFile(
        origin,
        '/api/v1/assistant/commands/hr.contract.export/download',
        'token-1',
        outPath,
        false,
        undefined,
        { params: { ids: [1, 2] }, operation_revision: '1' },
      );
      expect(dl.bytes).toBe(12);
      expect(await readFile(outPath, 'utf8')).toBe('PK-zip-bytes');
      expect(downloadRequest?.method).toBe('POST');
      expect(JSON.parse(downloadRequest!.body)).toEqual({
        params: { ids: [1, 2] },
        operation_revision: '1',
      });

      const sampleFile = join(dir, 'statement.csv');
      await writeFile(sampleFile, 'date,amount\n2026-12-10,100.00\n');
      const up = await uploadCommand(
        origin,
        'bank.import.preview',
        'token-1',
        { bank_account_id: 5, file: sampleFile },
        'bank-imp-001',
        '1',
      );
      expect(up.ok).toBe(true);
      expect(up.data).toEqual({ batch_id: 7, row_count: 3 });
      expect(uploadRequest?.method).toBe('POST');
      expect(uploadRequest?.body).toContain('name="params_json"');
      expect(uploadRequest?.body).toContain('"bank_account_id":5');
      expect(uploadRequest?.body).toContain('filename="statement.csv"');
    } finally {
      server.close();
    }
  });
});
