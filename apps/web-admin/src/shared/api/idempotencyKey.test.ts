import { expect, it, vi } from 'vitest';
import { createIdempotencyKey, createUuid } from './idempotencyKey';

it('uses secure randomness without requiring secure-context randomUUID', () => {
  const webCrypto = globalThis.crypto;
  vi.stubGlobal('crypto', { getRandomValues: webCrypto.getRandomValues.bind(webCrypto) });
  try {
    const first = createIdempotencyKey();
    expect(first).toMatch(/^[0-9a-f]{32}$/);
    expect(createIdempotencyKey()).not.toBe(first);
    const uuid = createUuid();
    expect(uuid).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(createUuid()).not.toBe(uuid);
  } finally {
    vi.unstubAllGlobals();
  }
});
