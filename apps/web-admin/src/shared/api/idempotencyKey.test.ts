import { expect, it, vi } from 'vitest';
import { createIdempotencyKey } from './idempotencyKey';

it('uses secure randomness without requiring secure-context randomUUID', () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal('crypto', { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  try {
    const first = createIdempotencyKey();
    expect(first).toMatch(/^[0-9a-f]{32}$/);
    expect(createIdempotencyKey()).not.toBe(first);
  } finally {
    vi.unstubAllGlobals();
  }
});
