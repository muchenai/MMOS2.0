/** Request nonce, not an authentication token. Works on LAN HTTP as well as HTTPS. */
export function createIdempotencyKey(): string {
  return Array.from(
    crypto.getRandomValues(new Uint8Array(16)),
    byte => byte.toString(16).padStart(2, '0'),
  ).join('');
}
