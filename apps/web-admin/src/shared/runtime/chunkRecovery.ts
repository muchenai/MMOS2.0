export const PRELOAD_RELOAD_STORAGE_KEY = "mmos:chunk-preload-reloaded";
export const PRELOAD_RELOAD_COOLDOWN_MS = 30_000;

const CHUNK_ERROR_PATTERNS = [
  /Failed to fetch dynamically imported module/i,
  /Importing a module script failed/i,
  /Loading (?:CSS )?chunk/i,
  /Unable to preload CSS for/i,
  /error loading dynamically imported module/i,
];

interface ReloadRecord {
  path: string;
  at: number;
}

export interface ChunkReloadOptions {
  storage?: Storage | null;
  locationKey?: string;
  now?: number;
  reload?: () => void;
}

function resolveStorage(storage?: Storage | null): Storage | null {
  if (storage !== undefined) return storage;
  if (typeof window === "undefined") return null;
  try {
    return window.sessionStorage;
  } catch {
    return null;
  }
}

function defaultLocationKey(): string {
  if (typeof window === "undefined") return "/";
  return `${window.location.pathname}${window.location.search}`;
}

export function isChunkLoadError(error: unknown): boolean {
  if (error instanceof Error) {
    if (error.name === "ChunkLoadError") return true;
    const text = `${error.name} ${error.message}`;
    return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(text));
  }
  const text = typeof error === "string" ? error : String(error ?? "");
  return CHUNK_ERROR_PATTERNS.some((pattern) => pattern.test(text));
}

function readReloadRecord(storage: Storage | null): ReloadRecord | null {
  if (!storage) return null;
  try {
    const raw = storage.getItem(PRELOAD_RELOAD_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<ReloadRecord>;
    if (typeof parsed.at === "number" && typeof parsed.path === "string") {
      return { path: parsed.path, at: parsed.at };
    }
  } catch {
    // Ignore unavailable or corrupted sessionStorage entries.
  }
  return null;
}

/**
 * Reloads at most once within the cooldown window when stale asset chunks fail to load.
 * Returns true if a reload was triggered, or false if guarded against a reload loop.
 */
export function tryReloadOnceForStaleChunk(options: ChunkReloadOptions = {}): boolean {
  const storage = resolveStorage(options.storage);
  const locationKey = options.locationKey ?? defaultLocationKey();
  const now = options.now ?? Date.now();
  const existing = readReloadRecord(storage);
  if (existing && now - existing.at < PRELOAD_RELOAD_COOLDOWN_MS) {
    return false;
  }
  try {
    storage?.setItem(
      PRELOAD_RELOAD_STORAGE_KEY,
      JSON.stringify({ path: locationKey, at: now } satisfies ReloadRecord),
    );
  } catch {
    // Proceed with one reload attempt even if sessionStorage cannot be written.
  }
  const reload = options.reload ?? (() => window.location.reload());
  reload();
  return true;
}

export function clearChunkReloadGuard(storage?: Storage | null): void {
  const target = resolveStorage(storage);
  if (!target) return;
  try {
    target.removeItem(PRELOAD_RELOAD_STORAGE_KEY);
  } catch {
    // Ignore storage cleanup errors in restricted environments.
  }
}

export function registerPreloadErrorHandler(options: ChunkReloadOptions = {}): () => void {
  if (typeof window === "undefined") return () => undefined;
  const onPreloadError = (event: Event) => {
    if (tryReloadOnceForStaleChunk(options)) {
      // Suppress Vite's immediate rethrow while the browser reloads fresh assets.
      event.preventDefault();
    }
  };
  window.addEventListener("vite:preloadError", onPreloadError);
  return () => window.removeEventListener("vite:preloadError", onPreloadError);
}
