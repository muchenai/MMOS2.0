import type { paths } from "../../../../packages/api-client/src/generated/schema";

/** Validate serialized samples against the generated real GET contract. */
export type PreviewRead<Path extends keyof paths> = paths[Path] extends {
  get: { responses: { 200: { content: { "application/json": infer Response } } } };
} ? Response : never;
