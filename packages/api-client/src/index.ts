import createClient from "openapi-fetch";

import type { paths } from "./generated/schema";

export type { components, operations, paths } from "./generated/schema";

export interface ErpApiClientOptions {
  baseUrl?: string;
  getCsrfToken?: () => string;
  onUnauthorized?: () => void;
}

export function createErpApiClient(options: ErpApiClientOptions = {}) {
  const client = createClient<paths>({
    baseUrl: options.baseUrl ?? "",
    credentials: "include",
  });
  client.use({
    onRequest({ request }) {
      if (!["GET", "HEAD", "OPTIONS"].includes(request.method)) {
        const token = options.getCsrfToken?.();
        if (token) request.headers.set("X-CSRFToken", token);
      }
      return request;
    },
    onResponse({ response }) {
      if (response.status === 401) options.onUnauthorized?.();
      return response;
    },
  });
  return client;
}
