import { execFileSync } from "node:child_process";

export interface BuildMetadata { revision: string | null; builtAt: string }
interface MetadataOptions { cwd: string; releaseRevision?: string; now?: Date }

export function runtimeMetadata({ cwd, releaseRevision, now = new Date() }: MetadataOptions): BuildMetadata {
  let revision: string | null = releaseRevision || null;
  if (revision && (!/^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(revision) || /^(unknown|none|null)$/i.test(revision))) {
    throw new Error("Invalid release revision identifier");
  }
  try {
    const git = (...args: string[]) => execFileSync("git", args, { cwd, encoding: "utf8", stdio: ["ignore", "pipe", "ignore"], timeout: 5000 }).trim();
    const head = git("rev-parse", "HEAD");
    const dirty = git("status", "--porcelain", "--untracked-files=normal");
    revision ??= head;
    if (dirty && !revision.endsWith("-dirty")) revision += "-dirty";
  } catch {
    // Source-free builds retain only the explicitly supplied release identity.
  }
  return { revision, builtAt: now.toISOString() };
}
