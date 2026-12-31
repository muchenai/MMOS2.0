export const PAGE_STATE_PREFIX = "mmos.page-state.v1.";

const LEGACY_EXACT_KEYS = [
  "trial-list-filters",
  "mmos:operating-report-return",
  "mmos:operating-report-columns",
  "mmos:hr-approval-return-path",
] as const;

const LEGACY_PREFIXES = [
  "mmos.todo-view.",
  "mmos.todo-page.",
  "mmos.hr-approval-directory.v1.",
  "mmos.capabilities.v1.",
] as const;

type LruEnvelope = {
  entries: Record<string, unknown>;
  order: string[];
};

export interface AccountPageStore {
  readonly accountKey: string | null;
  read<T>(slotKey: string, fallback: T, normalize?: (raw: unknown, fallback: T) => T): T;
  write<T>(slotKey: string, value: T): void;
  remove(slotKey: string): void;
  readLru<T>(
    bucketKey: string,
    entityKey: string,
    fallback: T,
    normalize?: (raw: unknown, fallback: T) => T,
  ): T;
  writeLru<T>(bucketKey: string, entityKey: string, value: T, maxEntries?: number): void;
  removeLru(bucketKey: string, entityKey: string): void;
  clear(): void;
}

function getStorage(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.sessionStorage : null;
  } catch {
    return null;
  }
}

function storageKey(accountKey: string, slotKey: string): string {
  return `${PAGE_STATE_PREFIX}${accountKey}:${slotKey}`;
}

function pruneOtherAccounts(accountKey: string): void {
  const storage = getStorage();
  if (!storage) return;
  const ownPrefix = `${PAGE_STATE_PREFIX}${accountKey}:`;
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < storage.length; i += 1) {
      const key = storage.key(i);
      if (!key) continue;
      if (
        (key.startsWith(PAGE_STATE_PREFIX) && !key.startsWith(ownPrefix)) ||
        (key.startsWith("mmos.hr-approval-directory.v1.") &&
          key !== `mmos.hr-approval-directory.v1.${accountKey}`) ||
        (key.startsWith("mmos.capabilities.v1.") && key !== `mmos.capabilities.v1.${accountKey}`)
      ) {
        toRemove.push(key);
      }
    }
    if (toRemove.length > 0) {
      for (const legacyKey of LEGACY_EXACT_KEYS) {
        if (storage.getItem(legacyKey) !== null) toRemove.push(legacyKey);
      }
    }
    for (const key of toRemove) storage.removeItem(key);
  } catch {
    // Ignore restricted/private-mode storage errors.
  }
}

function parseLru(raw: unknown): LruEnvelope {
  if (
    raw &&
    typeof raw === "object" &&
    "entries" in raw &&
    "order" in raw &&
    raw.entries &&
    typeof raw.entries === "object" &&
    !Array.isArray(raw.entries) &&
    Array.isArray(raw.order)
  ) {
    const entries = { ...(raw.entries as Record<string, unknown>) };
    const order = (raw.order as unknown[]).filter(
      (item): item is string => typeof item === "string" && item in entries,
    );
    return { entries, order };
  }
  return { entries: {}, order: [] };
}

export function createAccountPageStore(accountKey: string | null): AccountPageStore {
  const memory = new Map<string, unknown>();
  if (accountKey !== null) {
    pruneOtherAccounts(accountKey);
  }

  const readRaw = (slotKey: string): { found: boolean; value: unknown } => {
    if (memory.has(slotKey)) {
      return { found: true, value: memory.get(slotKey) };
    }
    if (accountKey === null) return { found: false, value: undefined };
    const storage = getStorage();
    if (!storage) return { found: false, value: undefined };
    try {
      const raw = storage.getItem(storageKey(accountKey, slotKey));
      if (raw === null) return { found: false, value: undefined };
      const parsed: unknown = JSON.parse(raw);
      memory.set(slotKey, parsed);
      return { found: true, value: parsed };
    } catch {
      return { found: false, value: undefined };
    }
  };

  const writeRaw = (slotKey: string, value: unknown): void => {
    memory.set(slotKey, value);
    if (accountKey === null) return;
    const storage = getStorage();
    if (!storage) return;
    try {
      storage.setItem(storageKey(accountKey, slotKey), JSON.stringify(value));
    } catch {
      // Keep in-memory state when storage quota is exceeded or disabled.
    }
  };

  const remove = (slotKey: string): void => {
    memory.delete(slotKey);
    if (accountKey === null) return;
    const storage = getStorage();
    if (!storage) return;
    try {
      storage.removeItem(storageKey(accountKey, slotKey));
    } catch {
      // Ignore storage errors.
    }
  };

  return {
    accountKey,
    read<T>(slotKey: string, fallback: T, normalize?: (raw: unknown, fallback: T) => T): T {
      const hit = readRaw(slotKey);
      if (!hit.found) return fallback;
      try {
        return normalize ? normalize(hit.value, fallback) : (hit.value as T);
      } catch {
        return fallback;
      }
    },
    write<T>(slotKey: string, value: T): void {
      writeRaw(slotKey, value);
    },
    remove,
    readLru<T>(
      bucketKey: string,
      entityKey: string,
      fallback: T,
      normalize?: (raw: unknown, fallback: T) => T,
    ): T {
      const hit = readRaw(bucketKey);
      if (!hit.found) return fallback;
      const envelope = parseLru(hit.value);
      if (!(entityKey in envelope.entries)) return fallback;
      try {
        const raw = envelope.entries[entityKey];
        return normalize ? normalize(raw, fallback) : (raw as T);
      } catch {
        return fallback;
      }
    },
    writeLru<T>(bucketKey: string, entityKey: string, value: T, maxEntries = 20): void {
      const hit = readRaw(bucketKey);
      const envelope = hit.found ? parseLru(hit.value) : { entries: {}, order: [] };
      const entries = { ...envelope.entries, [entityKey]: value };
      const order = [...envelope.order.filter((key) => key !== entityKey), entityKey];
      while (order.length > maxEntries) {
        const evicted = order.shift();
        if (evicted !== undefined) delete entries[evicted];
      }
      writeRaw(bucketKey, { entries, order });
    },
    removeLru(bucketKey: string, entityKey: string): void {
      const hit = readRaw(bucketKey);
      if (!hit.found) return;
      const envelope = parseLru(hit.value);
      if (!(entityKey in envelope.entries)) return;
      const entries = { ...envelope.entries };
      delete entries[entityKey];
      const order = envelope.order.filter((key) => key !== entityKey);
      writeRaw(bucketKey, { entries, order });
    },
    clear(): void {
      memory.clear();
      if (accountKey === null) return;
      const storage = getStorage();
      if (!storage) return;
      const ownPrefix = `${PAGE_STATE_PREFIX}${accountKey}:`;
      try {
        const toRemove: string[] = [];
        for (let i = 0; i < storage.length; i += 1) {
          const key = storage.key(i);
          if (key && key.startsWith(ownPrefix)) toRemove.push(key);
        }
        for (const key of toRemove) storage.removeItem(key);
      } catch {
        // Ignore storage errors.
      }
    },
  };
}

export function clearAllPersistedPageStates(): void {
  const storage = getStorage();
  if (!storage) return;
  try {
    const toRemove: string[] = [];
    for (let i = 0; i < storage.length; i += 1) {
      const key = storage.key(i);
      if (!key) continue;
      if (
        key.startsWith(PAGE_STATE_PREFIX) ||
        (LEGACY_EXACT_KEYS as readonly string[]).includes(key) ||
        LEGACY_PREFIXES.some((prefix) => key.startsWith(prefix))
      ) {
        toRemove.push(key);
      }
    }
    for (const key of toRemove) storage.removeItem(key);
  } catch {
    // Ignore storage errors.
  }
}

export function readLegacySessionKey(key: string): string | null {
  const storage = getStorage();
  if (!storage) return null;
  try {
    return storage.getItem(key);
  } catch {
    return null;
  }
}
