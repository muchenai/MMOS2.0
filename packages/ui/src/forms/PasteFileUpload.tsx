import { useEffect, useRef, useState, type ClipboardEvent } from "react";
import { Button } from "antd";
import { UploadOutlined } from "@ant-design/icons";
import {
  extractClipboardFiles,
  hasClipboardPlainText,
  isEditableElement,
  normalizeClipboardFile,
} from "./clipboardImage";

const PASTE_ZONE_ATTR = "data-paste-upload-zone";

function pasteShortcutLabel(): string {
  if (typeof navigator === "undefined") return "Ctrl+V";
  const platform = navigator.platform || navigator.userAgent || "";
  return /mac|iphone|ipad/i.test(platform) ? "⌘V" : "Ctrl+V";
}

function isHiddenByAncestor(element: HTMLElement): boolean {
  return Boolean(element.closest('[hidden], [aria-hidden="true"]'));
}

function isBlockedByTopmostModal(element: HTMLElement): boolean {
  if (typeof document === "undefined") return false;
  const wraps = Array.from(document.querySelectorAll<HTMLElement>(".ant-modal-wrap")).filter(
    (wrap) =>
      wrap.style.display !== "none" &&
      !wrap.hasAttribute("hidden") &&
      wrap.getAttribute("aria-hidden") !== "true",
  );
  if (wraps.length === 0) return false;
  let topmost = wraps[0];
  let highestZ = Number.parseInt(topmost.style.zIndex || "0", 10) || 0;
  for (let index = 1; index < wraps.length; index += 1) {
    const candidate = wraps[index];
    const z = Number.parseInt(candidate.style.zIndex || "0", 10) || 0;
    if (z >= highestZ) {
      highestZ = z;
      topmost = candidate;
    }
  }
  return !topmost.contains(element);
}

function isInsidePasteZone(target: EventTarget | null): boolean {
  if (!target || typeof target !== "object" || !("closest" in target)) return false;
  return Boolean((target as Element).closest(`[${PASTE_ZONE_ATTR}="true"]`));
}

export type PasteFileUploadProps = {
  accept: string;
  buttonLabel: string;
  inputAriaLabel?: string;
  inputId?: string;
  disabled?: boolean;
  pending?: boolean;
  pasteHint?: string;
  pasteReadyHint?: string;
  pasteZoneAriaLabel?: string;
  defaultPasteTarget?: boolean;
  strictJpg?: boolean;
  onFile: (file: File, source: "pick" | "paste") => void;
  onEmptyPaste?: () => void;
};

export function PasteFileUpload({
  accept,
  buttonLabel,
  inputAriaLabel,
  inputId,
  disabled = false,
  pending = false,
  pasteHint,
  pasteReadyHint,
  pasteZoneAriaLabel = "粘贴截图区域",
  defaultPasteTarget = false,
  strictJpg = false,
  onFile,
  onEmptyPaste,
}: PasteFileUploadProps) {
  const inputRef = useRef<HTMLInputElement>(null);
  const containerRef = useRef<HTMLDivElement>(null);
  const zoneRef = useRef<HTMLDivElement>(null);
  const [focused, setFocused] = useState(false);

  const onFileRef = useRef(onFile);
  const onEmptyPasteRef = useRef(onEmptyPaste);
  useEffect(() => {
    onFileRef.current = onFile;
    onEmptyPasteRef.current = onEmptyPaste;
  });

  const inactive = disabled || pending;
  const shortcut = pasteShortcutLabel();
  const idleText = pasteHint ?? `或点击此处按 ${shortcut} 粘贴截图`;
  const activeText = pasteReadyHint ?? `已就绪，请按 ${shortcut} 粘贴截图`;

  const handleZonePaste = (event: ClipboardEvent<HTMLDivElement>) => {
    if (inactive) return;
    event.preventDefault();
    event.stopPropagation();
    const files = extractClipboardFiles(event.clipboardData);
    if (files.length === 0) {
      onEmptyPasteRef.current?.();
      return;
    }
    const picked = files.find((item) => item.type.startsWith("image/")) ?? files[0];
    onFileRef.current(normalizeClipboardFile(picked, { strictJpg }), "paste");
  };

  useEffect(() => {
    if (!defaultPasteTarget || inactive || typeof document === "undefined") {
      return;
    }
    const handleDocumentPaste = (event: globalThis.ClipboardEvent) => {
      if (event.defaultPrevented) return;
      const container = containerRef.current;
      if (!container || !container.isConnected) return;
      if (isHiddenByAncestor(container) || isBlockedByTopmostModal(container)) return;
      if (isInsidePasteZone(event.target) || isInsidePasteZone(document.activeElement)) return;
      if (isEditableElement(event.target) || isEditableElement(document.activeElement)) return;
      if (hasClipboardPlainText(event.clipboardData)) return;
      const files = extractClipboardFiles(event.clipboardData);
      const image = files.find((item) => item.type.startsWith("image/"));
      if (!image) return;
      event.preventDefault();
      onFileRef.current(normalizeClipboardFile(image, { strictJpg }), "paste");
    };
    document.addEventListener("paste", handleDocumentPaste);
    return () => {
      document.removeEventListener("paste", handleDocumentPaste);
    };
  }, [defaultPasteTarget, inactive, strictJpg]);

  return (
    <div
      ref={containerRef}
      className={`mmos-paste-upload${focused ? " is-focused" : ""}${inactive ? " is-disabled" : ""}`}
      {...{ [PASTE_ZONE_ATTR]: "true" }}
      onPaste={handleZonePaste}
    >
      <Button
        icon={<UploadOutlined aria-hidden />}
        disabled={inactive}
        onClick={() => inputRef.current?.click()}
      >
        {buttonLabel}
      </Button>
      <div
        ref={zoneRef}
        tabIndex={inactive ? -1 : 0}
        className="mmos-paste-upload-zone"
        aria-label={pasteZoneAriaLabel}
        aria-disabled={inactive || undefined}
        onClick={() => {
          if (!inactive) zoneRef.current?.focus();
        }}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
      >
        {focused && !inactive ? activeText : idleText}
      </div>
      <input
        ref={inputRef}
        id={inputId}
        aria-label={inputAriaLabel}
        type="file"
        hidden
        style={{ display: "none" }}
        disabled={inactive}
        accept={accept}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) onFileRef.current(file, "pick");
          event.target.value = "";
        }}
      />
    </div>
  );
}
