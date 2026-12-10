import { createCipheriv, createDecipheriv, createHash, randomBytes } from 'node:crypto';
import { mkdir, unlink } from 'node:fs/promises';
import { join, resolve } from 'node:path';
import { CliError } from '../../runtime/output.js';
import { atomicJson, readJson } from '../../runtime/profile.js';
import type { CredentialBackend, KeyringProvider } from './types.js';

const KEY_PREFIX = 'mmos-key-v1:';
const KEY_BYTES = 32;
const IV_BYTES = 12;
const TAG_BYTES = 16;
const ACCOUNT_PATTERN = /^[0-9a-f]{64}$/;

interface EnvelopeRecord {
  version: number;
  alg: string;
  backend: string;
  iv: string;
  tag: string;
  ciphertext: string;
}

const digest = (value: string) => createHash('sha256').update(value).digest('hex');

export function assertAccountKey(account: string): void {
  if (!ACCOUNT_PATTERN.test(account)) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Invalid credential account identifier');
  }
}

export function encodeKeyMaterial(key: Buffer): string {
  if (key.length !== KEY_BYTES) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Invalid credential encryption key length');
  }
  return `${KEY_PREFIX}${key.toString('base64')}`;
}

export function decodeKeyMaterial(raw: string): Buffer {
  let text = raw.trim();
  if (!text) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Stored OS credential key material is empty');
  }
  // macOS security -w may emit hex-encoded bytes for some entries; decode before checking prefix.
  if (!text.startsWith(KEY_PREFIX) && /^(?:0x)?[0-9a-f]+$/i.test(text)) {
    const hex = text.startsWith('0x') || text.startsWith('0X') ? text.slice(2) : text;
    if (hex.length > 0 && hex.length % 2 === 0) {
      text = Buffer.from(hex, 'hex').toString('utf8').trim();
    }
  }
  if (!text.startsWith(KEY_PREFIX)) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Stored OS credential key material has an unexpected format');
  }
  const encoded = text.slice(KEY_PREFIX.length);
  if (!encoded || !/^[A-Za-z0-9+/]+=*$/.test(encoded)) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Stored OS credential key material is corrupted');
  }
  const decoded = Buffer.from(encoded, 'base64');
  if (decoded.length !== KEY_BYTES || decoded.toString('base64') !== encoded) {
    throw new CliError('SECURE_STORE_FAILED', 6, 'Stored OS credential key material is invalid');
  }
  return decoded;
}

function decodeStrictBase64(value: unknown, expectedLength?: number): Buffer {
  if (typeof value !== 'string') throw new CliError('SECURE_STORE_FAILED', 6);
  if (value.length > 0 && !/^[A-Za-z0-9+/]+=*$/.test(value)) throw new CliError('SECURE_STORE_FAILED', 6);
  const decoded = Buffer.from(value, 'base64');
  if (decoded.toString('base64') !== value) throw new CliError('SECURE_STORE_FAILED', 6);
  if (expectedLength !== undefined && decoded.length !== expectedLength) {
    throw new CliError('SECURE_STORE_FAILED', 6);
  }
  return decoded;
}

export class KeyringEnvelopeBackend implements CredentialBackend {
  readonly id: string;
  readonly name: string;
  readonly location: string;
  readonly account: string;
  private readonly aad: Buffer;

  constructor(
    private readonly directory: string,
    profile: string,
    origin: string,
    key: string,
    private readonly provider: KeyringProvider,
  ) {
    this.id = provider.id;
    this.name = provider.name;
    this.location = join(directory, `${key}.credentials.json`);
    this.account = digest(`${resolve(directory)}\n${profile}\n${origin}`);
    this.aad = Buffer.from(`mmos-cli:v2\n${provider.id}\n${profile}\n${origin}`, 'utf8');
  }

  async save(plaintext: string): Promise<void> {
    let key = await this.provider.getKey(this.account);
    if (!key) {
      key = randomBytes(KEY_BYTES);
      try {
        await this.provider.setKey(this.account, key);
      } catch (error) {
        key.fill(0);
        throw error;
      }
    }
    try {
      const iv = randomBytes(IV_BYTES);
      const cipher = createCipheriv('aes-256-gcm', key, iv);
      cipher.setAAD(this.aad);
      const ciphertext = Buffer.concat([cipher.update(plaintext, 'utf8'), cipher.final()]);
      const tag = cipher.getAuthTag();
      await mkdir(this.directory, { recursive: true, mode: 0o700 });
      const record: EnvelopeRecord = {
        version: 2,
        alg: 'aes-256-gcm',
        backend: this.provider.id,
        iv: iv.toString('base64'),
        tag: tag.toString('base64'),
        ciphertext: ciphertext.toString('base64'),
      };
      await atomicJson(this.location, record);
    } finally {
      key.fill(0);
    }
  }

  async load(): Promise<string | null> {
    const stored = await readJson<EnvelopeRecord | null>(this.location, null);
    if (!stored) {
      // Probe the OS secure store before returning null so login fails closed if unavailable.
      const existing = await this.provider.getKey(this.account);
      if (existing) existing.fill(0);
      return null;
    }
    if (
      typeof stored !== 'object' ||
      stored.version !== 2 ||
      stored.alg !== 'aes-256-gcm' ||
      stored.backend !== this.provider.id
    ) {
      throw new CliError('SECURE_STORE_FAILED', 6, `Credential file does not match ${this.provider.name} format`);
    }
    const iv = decodeStrictBase64(stored.iv, IV_BYTES);
    const tag = decodeStrictBase64(stored.tag, TAG_BYTES);
    const ciphertext = decodeStrictBase64(stored.ciphertext);
    const key = await this.provider.getKey(this.account);
    if (!key) {
      throw new CliError(
        'SECURE_STORE_FAILED',
        6,
        `Encryption key not found in ${this.provider.name} for local credentials at ${this.location}`,
      );
    }
    try {
      const decipher = createDecipheriv('aes-256-gcm', key, iv);
      decipher.setAAD(this.aad);
      decipher.setAuthTag(tag);
      return Buffer.concat([decipher.update(ciphertext), decipher.final()]).toString('utf8');
    } catch {
      throw new CliError('SECURE_STORE_FAILED', 6, `Failed to decrypt credentials with ${this.provider.name}`);
    } finally {
      key.fill(0);
    }
  }

  async clear(): Promise<void> {
    await this.provider.deleteKey(this.account);
    await unlink(this.location).catch(error => {
      if ((error as NodeJS.ErrnoException).code !== 'ENOENT') throw error;
    });
  }
}
