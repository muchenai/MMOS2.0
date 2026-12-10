import { downloadFile } from '../runtime/download.js';
import { uploadCommand, uploadFile } from '../runtime/upload.js';
import { commandSpec, expandRequestedScopes, invocationPayload, validateParams } from '../commands.js';
import { HttpClient, type RequestOptions } from '../runtime/http.js';
import { CliError, result, type Envelope } from '../runtime/output.js';
import { CredentialStore, withLock, type Credentials, type Device, type Tokens } from './credentials.js';

const base = '/api/v1/iam/cli';
function requireState(state: Credentials | null): Credentials {
  if (!state) throw new CliError('LOGIN_REQUIRED', 3, 'Run auth login');
  if (state.repair_required) throw new CliError('REPAIR_REQUIRED', 3, 'Credential result was lost. Run auth login to pair again');
  if (state.auth_invalid) throw new CliError('LOGIN_REQUIRED', 3, 'Server rejected this grant. Run auth login');
  return state;
}
function invalidAuthentication(error: unknown): boolean {
  return error instanceof CliError && error.exitCode === 3 && !!error.envelope &&
    ['AUTHENTICATION_REQUIRED', 'REFRESH_REUSED'].includes(error.code);
}
function recoveryInfo(state: Credentials, origin: string): object {
  return state.recovery ? { ...state.recovery, revoke_uri: `${origin}/cli/devices` } : {};
}
function verifyTokens(tokens: Tokens | undefined, state: Credentials): Tokens {
  const strings: (keyof Tokens)[] = ['instance_id', 'grant_id', 'access_token', 'refresh_token'];
  const dates: (keyof Tokens)[] = ['access_expires_at', 'refresh_expires_at', 'grant_expires_at'];
  if (!tokens || tokens.instance_id !== state.instance_id ||
      strings.some(key => typeof tokens[key] !== 'string' || !tokens[key] || tokens[key].length > 256) ||
      dates.some(key => typeof tokens[key] !== 'string' || !/(?:Z|[+-]\d\d:\d\d)$/.test(tokens[key]) || !Number.isFinite(Date.parse(tokens[key])))) throw new CliError('INSTANCE_MISMATCH', 3);
  return tokens;
}
export class Session {
  constructor(public http: HttpClient, public store: CredentialStore) {}
  async token(): Promise<string> {
    return this.store.lock(async () => this.accessToken(requireState(await this.store.load())));
  }
  // Call while holding the profile lock, including login's existing-state probe.
  private async accessToken(state: Credentials): Promise<string> {
    const tokens = verifyTokens(state.tokens, state);
    if (Date.parse(tokens.refresh_expires_at) <= Date.now()) throw new CliError('LOGIN_REQUIRED', 3);
    if (Date.parse(tokens.access_expires_at) > Date.now() + 30_000) return tokens.access_token;
    return withLock(this.store.directory, `${this.http.origin}\n${state.instance_id}\n${tokens.grant_id}`, async () => {
      // Persist uncertainty before the single-use request, including process termination.
      state.repair_required = true;
      await this.store.save(state);
      try {
        const response = await this.http.request<Tokens>(`${base}/tokens/refresh`, { refresh_token: tokens.refresh_token });
        const refreshed = verifyTokens(response.data, state);
        if (refreshed.grant_id !== tokens.grant_id) throw new CliError('INSTANCE_MISMATCH', 3);
        state.tokens = refreshed;
        state.repair_required = false;
        await this.store.save(state);
        return refreshed.access_token;
      } catch (error) {
        if (invalidAuthentication(error)) {
          state.auth_invalid = true;
          state.repair_required = false;
          await this.store.save(state);
          throw error;
        }
        throw new CliError('REPAIR_REQUIRED', 3, 'Refresh result is unavailable. Run auth login to pair again');
      }
    });
  }
  async login(scopes?: string[]): Promise<Envelope> {
    const requested = expandRequestedScopes(scopes);
    return this.store.lock(async () => {
      const previous = await this.store.load();
      const liveGrant = previous?.tokens && Date.parse(verifyTokens(previous.tokens, previous).grant_expires_at) > Date.now();
      if (previous?.tokens && liveGrant && !previous.repair_required && !previous.auth_invalid) {
        try {
          const token = await this.accessToken(previous);
          const session = await this.http.request<{ instance_id: string }>(`${base}/session`, undefined, token);
          if (session.data?.instance_id !== previous.instance_id) throw new CliError('INSTANCE_MISMATCH', 3);
        } catch (error) {
          if (!invalidAuthentication(error)) throw error;
          previous.auth_invalid = true;
          previous.repair_required = false;
          await this.store.save(previous);
        }
        if (!previous.auth_invalid) throw new CliError('LOGOUT_REQUIRED', 3, 'Run auth logout before pairing another grant');
      }
      let recovery = previous?.recovery;
      if (previous?.pending && Date.parse(previous.pending.expires_at) <= Date.now()) {
        recovery = { ...recovery, previous_request_id: recovery?.previous_request_id ?? previous.pending.id };
      } else if (previous?.pending) {
        try {
          const cancelled = await this.http.request<{ cancelled: boolean }>(`${base}/device-requests/${encodeURIComponent(previous.pending.id)}/cancel`, { device_secret: previous.pending.device_secret });
          if (cancelled.data?.cancelled !== true) throw new CliError('PROTOCOL_MISMATCH', 6);
        } catch { throw new CliError('PAIRING_CANCEL_FAILED', 6, `Previous pairing could not be cancelled. Review and revoke devices at ${this.http.origin}/cli/devices. Local pending credentials were retained at ${this.store.path}`); }
      }
      if (liveGrant && previous?.repair_required && !previous.auth_invalid && previous.tokens) {
        if (recovery?.previous_grant_id && recovery.previous_grant_id !== previous.tokens.grant_id) throw new CliError('RECOVERY_REVIEW_REQUIRED', 3, `Review previous grants at ${this.http.origin}/cli/devices before replacing local recovery state at ${this.store.path}`);
        recovery = { ...recovery, previous_grant_id: previous.tokens.grant_id };
      }
      const response = await this.http.request<Device>(`${base}/device-requests`, { device_name: `mmos-cli ${process.platform}`, scopes: [...new Set(requested)] });
      const device = response.data;
      if (!device || ['id', 'device_secret', 'instance_id', 'verification_code', 'verification_uri', 'expires_at'].some(key => typeof device[key as keyof Device] !== 'string' || !device[key as keyof Device]) || !Number.isFinite(Date.parse(device.expires_at)) || !Number.isFinite(device.interval) || device.interval < 1 || device.interval > 60) throw new CliError('PROTOCOL_MISMATCH', 6);
      const verification = new URL(device.verification_uri, this.http.origin);
      if (verification.origin !== this.http.origin) throw new CliError('ORIGIN_MISMATCH', 6);
      try {
        await this.store.save({ origin: this.http.origin, instance_id: device.instance_id, pending: { ...device, next_poll_at: Date.now() + device.interval * 1000 }, ...(recovery ? { recovery } : {}) });
      } catch (saveError) {
        await this.http.request(`${base}/device-requests/${encodeURIComponent(device.id)}/cancel`, { device_secret: device.device_secret }).catch(() => {});
        throw saveError;
      }
      return { ...response, data: { request_id: device.id, verification_uri: verification.href, verification_code: device.verification_code, expires_at: device.expires_at, interval: device.interval, ...(recovery ? { ...recovery, revoke_uri: `${this.http.origin}/cli/devices` } : {}) } };
    });
  }
  async wait(requestId?: string): Promise<Envelope> {
    return this.store.lock(async () => {
      const state = requireState(await this.store.load());
      const device = state.pending;
      if (!device || (requestId && device.id !== requestId)) throw new CliError('PAIRING_NOT_FOUND', 3);
      const expires = Date.parse(device.expires_at);
      while (Date.now() < expires) {
        const pause = Math.min(Math.max(0, (device.next_poll_at ?? 0) - Date.now()), expires - Date.now());
        if (pause) await new Promise(resolve => setTimeout(resolve, pause));
        if (Date.now() >= expires) break;
        state.repair_required = true;
        await this.store.save(state);
        try {
          const response = await this.http.request<Tokens>(`${base}/device-requests/${encodeURIComponent(device.id)}/token`, { device_secret: device.device_secret });
          state.tokens = verifyTokens(response.data, state);
          delete state.pending;
          state.repair_required = false;
          await this.store.save(state);
          return { ...response, data: { authenticated: true, instance_id: state.instance_id, grant_id: state.tokens.grant_id, ...recoveryInfo(state, this.http.origin) } };
        } catch (error) {
          if (!(error instanceof CliError) || !['AUTHORIZATION_PENDING', 'SLOW_DOWN'].includes(error.code)) throw new CliError('REPAIR_REQUIRED', 3, 'Pairing ended or its result was lost. Run auth login again');
          if (error.code === 'SLOW_DOWN') device.interval = Math.min(60, device.interval + 5);
          device.next_poll_at = Date.now() + Math.max(2, device.interval) * 1000;
          state.repair_required = false;
          await this.store.save(state);
        }
      }
      throw new CliError('PAIRING_EXPIRED', 3);
    });
  }
  async request<T>(path: string, body?: unknown, options?: RequestOptions): Promise<Envelope<T>> {
    return this.authenticated(token => this.http.request<T>(path, body, token, options));
  }
  async download(id: number, output: string, overwrite = false) {
    return this.authenticated(token => downloadFile(this.http.origin, `/api/v1/assistant/files/${id}/download`, token, output, overwrite));
  }
  async downloadCommand(commandId: string, params: Record<string, unknown>, revision: string, output: string, overwrite = false) {
    return this.authenticated(token => downloadFile(
      this.http.origin,
      `/api/v1/assistant/commands/${encodeURIComponent(commandId)}/download`,
      token,
      output,
      overwrite,
      undefined,
      { params, operation_revision: revision },
    ));
  }
  async upload(params: Record<string, unknown>, key: string) {
    const spec = commandSpec('file.upload');
    if (spec.transport !== 'multipart' || spec.idempotency_mode !== 'upload_receipt') throw new CliError('PROTOCOL_MISMATCH', 6);
    validateParams(spec.command_id, params);
    invocationPayload({ id: spec.command_id, path: spec.cli_path, params, flags: { 'idempotency-key': key }, format: 'json' }, params);
    return this.authenticated(token => uploadFile(this.http.origin, token, params, key, spec.operation_revision));
  }
  async uploadCommand(commandId: string, params: Record<string, unknown>, key: string) {
    const spec = commandSpec(commandId);
    if (spec.transport !== 'multipart') throw new CliError('PROTOCOL_MISMATCH', 6);
    validateParams(spec.command_id, params);
    invocationPayload({ id: spec.command_id, path: spec.cli_path, params, flags: { 'idempotency-key': key }, format: 'json' }, params);
    return this.authenticated(token => uploadCommand(
      this.http.origin,
      spec.command_id,
      token,
      params,
      key,
      spec.operation_revision,
      spec.binary_spec?.file_field ?? 'file',
      spec.binary_spec?.max_bytes ?? 20 * 1024 * 1024,
    ));
  }
  private async authenticated<T>(action: (token:string) => Promise<T>): Promise<T> {
    const token = await this.token();
    try { return await action(token); }
    catch (error) {
      if (invalidAuthentication(error)) await this.store.lock(async () => {
        const state = await this.store.load();
        if (state?.tokens?.access_token === token) {
          state.auth_invalid = true;
          state.repair_required = false;
          await this.store.save(state);
        }
      });
      throw error;
    }
  }
  async status(): Promise<Envelope> {
    const response = await this.request<{ instance_id: string }>(`${base}/session`);
    const state = requireState(await this.store.load());
    if (response.data?.instance_id !== state.instance_id) throw new CliError('INSTANCE_MISMATCH', 3);
    return response;
  }
  async logout(): Promise<Envelope> {
    return this.store.lock(async () => {
      const state = await this.store.load();
      if (!state) return result({ authenticated: false });
      if (!state.tokens && state.pending && Date.parse(state.pending.expires_at) <= Date.now()) {
        state.recovery = { ...state.recovery, previous_request_id: state.recovery?.previous_request_id ?? state.pending.id };
        delete state.pending;
        delete state.repair_required;
        await this.store.save(state);
        return result({ authenticated: false, ...recoveryInfo(state, this.http.origin) });
      }
      let response: Envelope<{ revoked?: boolean; cancelled?: boolean }>;
      if (state.tokens) {
        response = await this.http.request(`${base}/logout`, { refresh_token: state.tokens.refresh_token });
        if (response.data?.revoked !== true) throw new CliError('PROTOCOL_MISMATCH', 6);
      } else if (state.pending) {
        response = await this.http.request(`${base}/device-requests/${encodeURIComponent(state.pending.id)}/cancel`, { device_secret: state.pending.device_secret });
        if (response.data?.cancelled !== true) throw new CliError('PROTOCOL_MISMATCH', 6);
      } else return result({ authenticated: false, ...recoveryInfo(state, this.http.origin) });
      if (state.recovery) {
        await this.store.save({ origin: state.origin, instance_id: state.instance_id, recovery: state.recovery });
        return { ...response, data: { ...response.data, ...recoveryInfo(state, this.http.origin) } };
      }
      await this.store.clear();
      return response;
    });
  }
}
