import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';
import { scopeLabels } from './presentation';
it('labels every manifest scope in Chinese', () => {
  const manifest = JSON.parse(readFileSync('../../contracts/cli/manifest.json', 'utf8'));
  for (const command of manifest.commands) expect(scopeLabels[command.scope], command.scope).toMatch(/[\u4e00-\u9fff]/);
});
