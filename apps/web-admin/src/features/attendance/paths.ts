/** Kept dependency-free so the lazily loaded attendance chunk is not pulled in by callers. */
export const attendanceProjectPath =
  /^\/attendance\/projects(?:\/(\d+))?(?:\/month\/(\d{4}-\d{2}))?$/;

/** Paths served by the legacy attendance shell's three tabs. */
export function isLegacyWorkspacePath(path: string) {
  return (
    path === "/attendance" ||
    path === "/attendance/batches" ||
    attendanceProjectPath.test(path)
  );
}
