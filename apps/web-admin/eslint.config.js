import js from '@eslint/js';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';
import tseslint from 'typescript-eslint';

// 业务代码只经 shared/api（生成的 API Client 与 request.ts）发请求：裸 fetch 不会触发 403 权限刷新、
// 不会回显 422 字段错误，路径和方法也没有类型检查（docs/engineering/2026-12-22-new-feature-guardrails.md）。
const useGeneratedClient = '请改用 shared/api 的生成客户端或 request.ts（multipartBody、blobResult 等）发请求';

export default tseslint.config(
  { ignores: ['dist'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended, reactHooks.configs.flat.recommended],
    languageOptions: {
      ecmaVersion: 2022,
      globals: globals.browser,
    },
    plugins: {
      'react-refresh': reactRefresh,
    },
    rules: {
      'react-refresh/only-export-components': ['error', { allowConstantExport: true }],
    },
  },
  {
    // 测试与浏览器夹具需要模拟 fetch，不受此限制。
    files: ['src/**/*.{ts,tsx}'],
    ignores: ['src/shared/api/**', 'src/test/**', '**/*.test.{ts,tsx}'],
    rules: {
      'no-restricted-globals': [
        'error',
        { name: 'fetch', message: useGeneratedClient },
        { name: 'XMLHttpRequest', message: useGeneratedClient },
      ],
      'no-restricted-properties': [
        'error',
        { object: 'window', property: 'fetch', message: useGeneratedClient },
        { object: 'globalThis', property: 'fetch', message: useGeneratedClient },
        { object: 'self', property: 'fetch', message: useGeneratedClient },
      ],
    },
  },
);
