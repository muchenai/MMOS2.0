export const USER_ACTIVITY_WINDOW_MS = 5 * 60 * 1000;

const ACTIVITY_EVENTS = [
  "pointerdown",
  "keydown",
  "wheel",
  "touchstart",
  "input",
  "submit",
] as const;

let lastInteractionAt = Date.now();
let listenersAttached = false;

function handleUserInteraction() {
  if (typeof document !== "undefined" && document.visibilityState === "hidden") return;
  lastInteractionAt = Date.now();
}

function ensureActivityListeners() {
  if (listenersAttached || typeof window === "undefined") return;
  listenersAttached = true;
  for (const eventName of ACTIVITY_EVENTS) {
    window.addEventListener(eventName, handleUserInteraction, {
      capture: true,
      passive: true,
    });
  }
}

ensureActivityListeners();

export function markUserActive(now = Date.now()) {
  ensureActivityListeners();
  lastInteractionAt = now;
}

export function isUserRecentlyActive(now = Date.now()): boolean {
  ensureActivityListeners();
  if (now < lastInteractionAt) lastInteractionAt = now;
  return now - lastInteractionAt <= USER_ACTIVITY_WINDOW_MS;
}

export function resetUserActivityForTest(timestamp = Date.now()) {
  ensureActivityListeners();
  lastInteractionAt = timestamp;
}
