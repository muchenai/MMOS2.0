import { defineConfig } from 'vitest/config';

// Windows CurrentUser DPAPI and real CLI subprocess integration tests need more than 5s under load.
export default defineConfig({
  test: {
    testTimeout: 30_000,
  },
});
