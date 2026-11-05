export const BEFORE_NAVIGATE = "mmos:before-navigate";

export function canLeavePage() {
  return window.dispatchEvent(new Event(BEFORE_NAVIGATE, { cancelable: true }));
}
