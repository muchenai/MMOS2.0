const IMAGE_EXTENSION_BY_MIME: Record<string, string> = {
  "image/png": ".png",
  "image/jpeg": ".jpg",
  "image/webp": ".webp",
};

const GENERIC_CLIPBOARD_NAME =
  /^(?:image|blob|clipboard|screenshot|pasted[-_ ]?image)(?:\.[a-z0-9]+)?$/i;

const NON_TEXT_INPUT_TYPES = new Set([
  "file",
  "button",
  "submit",
  "reset",
  "checkbox",
  "radio",
  "image",
]);

function formatTimestamp(now: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return [
    now.getFullYear(),
    pad(now.getMonth() + 1),
    pad(now.getDate()),
    "-",
    pad(now.getHours()),
    pad(now.getMinutes()),
    pad(now.getSeconds()),
  ].join("");
}

export function isEditableElement(target: EventTarget | null): boolean {
  if (!target || typeof target !== "object" || !("tagName" in target)) {
    return false;
  }
  const element = target as HTMLElement;
  const tag = element.tagName?.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") {
    return true;
  }
  if (tag === "INPUT") {
    const inputType = (element as HTMLInputElement).type?.toLowerCase() || "text";
    return !NON_TEXT_INPUT_TYPES.has(inputType);
  }
  if (element.isContentEditable) {
    return true;
  }
  const editableAttr = element.getAttribute?.("contenteditable");
  if (editableAttr === "" || editableAttr === "true") {
    return true;
  }
  return Boolean(element.closest?.('[contenteditable="true"], [contenteditable=""]'));
}

export function extractClipboardFiles(data: DataTransfer | null | undefined): File[] {
  if (!data) return [];
  const fromItems: File[] = [];
  if (data.items) {
    for (let index = 0; index < data.items.length; index += 1) {
      const item = data.items[index];
      if (item && item.kind === "file" && typeof item.getAsFile === "function") {
        const file = item.getAsFile();
        if (file) fromItems.push(file);
      }
    }
  }
  if (fromItems.length > 0) {
    return fromItems;
  }
  if (data.files && data.files.length > 0) {
    return Array.from(data.files).filter((file): file is File => Boolean(file));
  }
  return [];
}

export function hasClipboardPlainText(data: DataTransfer | null | undefined): boolean {
  if (!data || typeof data.getData !== "function") return false;
  try {
    return data.getData("text/plain").length > 0;
  } catch {
    return false;
  }
}

export type NormalizeClipboardFileOptions = {
  prefix?: string;
  now?: Date;
  strictJpg?: boolean;
};

/**
 * Ensures clipboard-pasted images carry a readable filename with an extension
 * matching their MIME type so backend extension + content validation succeeds.
 */
export function normalizeClipboardFile(
  file: File,
  options: NormalizeClipboardFileOptions = {},
): File {
  const mime = (file.type || "").toLowerCase();
  const canonicalExt = IMAGE_EXTENSION_BY_MIME[mime];
  if (!canonicalExt) {
    return file;
  }
  const trimmed = (file.name || "").trim();
  const now = options.now ?? new Date();
  const prefix = options.prefix ?? "粘贴截图";

  if (!trimmed || GENERIC_CLIPBOARD_NAME.test(trimmed)) {
    const generatedName = `${prefix}-${formatTimestamp(now)}${canonicalExt}`;
    return new File([file], generatedName, {
      type: mime,
      lastModified: file.lastModified || now.getTime(),
    });
  }

  if (options.strictJpg && mime === "image/jpeg" && /\.jpeg$/i.test(trimmed)) {
    return new File([file], trimmed.replace(/\.jpeg$/i, ".jpg"), {
      type: mime,
      lastModified: file.lastModified || now.getTime(),
    });
  }

  if (!/\.[a-z0-9]{1,8}$/i.test(trimmed)) {
    return new File([file], `${trimmed}${canonicalExt}`, {
      type: mime,
      lastModified: file.lastModified || now.getTime(),
    });
  }

  return file;
}

/**
 * Best-effort local thumbnail URL creation; returns undefined if the runtime
 * rejects the File object (for example jsdom File vs Node global URL.createObjectURL).
 */
export function createSafeObjectUrl(file: Blob): string | undefined {
  if (typeof URL === "undefined" || typeof URL.createObjectURL !== "function") {
    return undefined;
  }
  try {
    return URL.createObjectURL(file);
  } catch {
    return undefined;
  }
}

export function revokeSafeObjectUrl(url: string | undefined): void {
  if (!url || typeof URL === "undefined" || typeof URL.revokeObjectURL !== "function") {
    return;
  }
  try {
    URL.revokeObjectURL(url);
  } catch {
    // Ignore revoke errors during teardown.
  }
}
