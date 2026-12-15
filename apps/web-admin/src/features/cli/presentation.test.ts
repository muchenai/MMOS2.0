import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { cliFailureDetail, resolveGrantScopeLabels, resolveScopeDetails, type ScopeDetail } from './presentation';

it('labels every manifest scope in Chinese via server scope metadata', () => {
  const manifest = JSON.parse(readFileSync('../../contracts/cli/manifest.json', 'utf8')) as {
    scopes: ScopeDetail[];
    commands: Array<{ scope: string }>;
  };
  const uniqueScopes = [...new Set(manifest.commands.map(command => command.scope))];
  const { details, unknownScopes } = resolveScopeDetails(uniqueScopes, manifest.scopes);
  expect(unknownScopes).toEqual([]);
  expect(details).toHaveLength(uniqueScopes.length);
  for (const detail of details) {
    expect(detail.label, detail.scope).toMatch(/[\u4e00-\u9fff]/);
    expect(detail.group_label, detail.scope).toMatch(/[\u4e00-\u9fff]/);
    expect(detail.domain_label, detail.scope).toMatch(/[\u4e00-\u9fff]/);
  }
});

it('maps CLI failure envelopes to localized Chinese messages and extracts request_id', () => {
  expect(cliFailureDetail({
    ok: false,
    meta: { request_id: 'meta-req-1' },
    error: { code: 'UNKNOWN_PLAN', hint: 'Request rejected' },
  })).toEqual({
    message: '计划不存在、已失效或当前账号无权查看',
    requestId: 'meta-req-1',
  });

  expect(cliFailureDetail(
    { ok: false, error: { code: 'UNRECOGNIZED_CODE_42' } },
    { headers: { get: name => (name === 'X-Request-ID' ? 'hdr-req-2' : null) } },
  )).toEqual({
    message: '服务处理异常，请稍后重试',
    requestId: 'hdr-req-2',
  });

  expect(resolveGrantScopeLabels(['project:read', 'custom:scope'], [
    { scope: 'custom:scope', domain: 'd', domain_label: '域', group: 'g', group_label: '组', label: '自定义权限', risk: 'read', confirmation_mode: 'none' },
  ])).toEqual(['读取项目', '自定义权限']);
});
