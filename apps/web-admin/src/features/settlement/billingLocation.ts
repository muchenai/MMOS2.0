export function billingRequestIdFromLocation(): number | undefined {
  const value = new URLSearchParams(window.location.search).get("billing_request_id");
  if (!value || !/^[1-9]\d*$/.test(value)) return undefined;
  const id = Number(value);
  return Number.isSafeInteger(id) ? id : undefined;
}
