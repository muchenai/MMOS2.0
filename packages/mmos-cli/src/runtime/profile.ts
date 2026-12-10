import { mkdir, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { homedir } from 'node:os';
import { randomUUID } from 'node:crypto';
import { CliError } from './output.js';

export const MISSING = Symbol('MISSING');

export function normalizeOrigin(value: string): string {
  let url: URL;
  try { url = new URL(value); } catch { throw new CliError('INVALID_ORIGIN'); }
  const authority = value.match(/^https?:\/\/([^/\\\s?#]+)\/?$/i)?.[1];
  const loopback = authority?.match(/^(localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i);
  if (!authority || url.username || url.password || url.search || url.hash || url.pathname !== '/' ||
      (url.protocol !== 'https:' && !(url.protocol === 'http:' && loopback))) throw new CliError('INVALID_ORIGIN');
  return url.origin;
}

export const configDir = () => process.env.MMOS_CLI_HOME ?? join(homedir(), '.mmos-cli');
export async function atomicJson(path: string, value: unknown): Promise<void> {
  const temporary = `${path}.${randomUUID()}.tmp`;
  await writeFile(temporary, JSON.stringify(value), { mode: 0o600, flag: 'wx' });
  try {
    await rename(temporary, path);
  } catch (error) {
    await unlink(temporary).catch(() => {});
    throw error;
  }
}
export async function readJson<T>(path: string, fallback: T): Promise<T> {
  try { return JSON.parse(await readFile(path, 'utf8')) as T; }
  catch (error) { if ((error as NodeJS.ErrnoException).code === 'ENOENT') return fallback; throw new CliError('LOCAL_STATE_INVALID', 6); }
}
interface Profiles { active?: string; profiles: Record<string, { origin: string }> }
export class ProfileStore {
  constructor(public directory = configDir()) {}
  async load(): Promise<Profiles> {
    const raw = await readJson<unknown>(join(this.directory, 'profiles.json'), MISSING);
    if (raw === MISSING) return { profiles: {} };
    if (!raw || typeof raw !== 'object' || Array.isArray(raw) || typeof (raw as Profiles).profiles !== 'object' || !(raw as Profiles).profiles || Array.isArray((raw as Profiles).profiles)) {
      throw new CliError('LOCAL_STATE_INVALID', 6);
    }
    return raw as Profiles;
  }
  async add(name: string, origin: string): Promise<void> {
    if (!/^[a-zA-Z0-9_-]{1,64}$/.test(name)) throw new CliError('INVALID_PROFILE_NAME');
    origin = normalizeOrigin(origin);
    const state = await this.load();
    if (Object.hasOwn(state.profiles, name) && state.profiles[name].origin !== origin) throw new CliError('PROFILE_TARGET_CHANGED', 2, 'Create a new profile and pair this target');
    state.profiles[name] = { origin };
    state.active ??= name;
    await mkdir(this.directory, { recursive: true, mode: 0o700 });
    await atomicJson(join(this.directory, 'profiles.json'), state);
  }
  async use(name: string): Promise<void> {
    const state = await this.load();
    if (!Object.hasOwn(state.profiles, name)) throw new CliError('PROFILE_NOT_FOUND');
    state.active = name;
    await atomicJson(join(this.directory, 'profiles.json'), state);
  }
  async select(name?: string): Promise<{ name: string; origin: string }> {
    const state = await this.load();
    name ??= state.active;
    if (!name || !Object.hasOwn(state.profiles, name)) throw new CliError('PROFILE_REQUIRED', 2, 'Run profile add NAME --url URL');
    return { name, origin: normalizeOrigin(state.profiles[name].origin) };
  }
}
