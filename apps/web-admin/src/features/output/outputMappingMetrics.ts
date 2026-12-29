import type { Schema } from "../projects/api";

const identityColumns = ["工号", "人员类型"];

export function computeOutputMappingMetrics(
  preview: Schema["OutputMappingPreview"] | undefined,
  mapping: Record<string, string>,
  confirmed: boolean,
) {
  const matchedColumns =
    preview?.canonical_columns.filter((target) =>
      preview.actual_columns.includes(mapping[target] || target),
    ) || [];
  const usedColumns = new Set(
    matchedColumns.map((target) => mapping[target] || target),
  );
  const skippedColumns =
    preview?.actual_columns.filter((column) => !usedColumns.has(column)) || [];
  const suggestedMapping = Object.fromEntries(
    Object.entries(preview?.suggested_mapping || {}).filter(
      ([target, source]) => !mapping[target] && !usedColumns.has(source),
    ),
  );
  const normalColumns = matchedColumns.filter(
    (target) => !mapping[target] || confirmed,
  );
  const unmatchedColumns =
    preview?.canonical_columns.filter(
      (target) => !normalColumns.includes(target),
    ) || [];
  const pendingColumns = unmatchedColumns.filter(
    (target) => mapping[target] || preview?.suggested_mapping[target],
  );
  const missingColumns =
    preview?.canonical_columns.filter(
      (target) => !preview.actual_columns.includes(target) && !mapping[target],
    ) || [];
  const required = preview?.required_columns ?? preview?.missing_required_columns ?? [];
  const remainingMissingRequired = required.filter(
    (target) => !identityColumns.includes(target) && !matchedColumns.includes(target),
  );
  if (identityColumns.some((column) => preview?.canonical_columns.includes(column)) &&
      !identityColumns.some((column) => matchedColumns.includes(column))) {
    remainingMissingRequired.push("工号或人员类型");
  }
  const customMappingEntries = Object.entries(mapping).filter(([, source]) =>
    Boolean(source),
  );
  return {
    matchedColumns,
    usedColumns,
    skippedColumns,
    suggestedMapping,
    normalColumns,
    unmatchedColumns,
    pendingColumns,
    missingColumns,
    remainingMissingRequired,
    customMappingEntries,
  };
}
