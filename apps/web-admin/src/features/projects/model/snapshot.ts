export type RequirementSnapshot = Record<string, unknown> & {
  version: number;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function parseRequirementSnapshot(
  snapshot: Record<string, unknown>,
): RequirementSnapshot | null {
  const requirement = snapshot.requirement;
  if (!isRecord(requirement) || typeof requirement.version !== "number")
    return null;
  return requirement as RequirementSnapshot;
}
