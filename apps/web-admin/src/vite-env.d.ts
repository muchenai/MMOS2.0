/// <reference types="vite/client" />
interface ImportMetaEnv {
  readonly VITE_CSRF_COOKIE_NAME?: string;
}

declare const __MMOS_BUILD__: Readonly<{ revision: string | null; builtAt: string }>;
