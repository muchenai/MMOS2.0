import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { resolveScopeDetails, type ScopeDetail } from './presentation';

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
