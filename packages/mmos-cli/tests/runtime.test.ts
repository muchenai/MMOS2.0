import { describe, expect, it } from 'vitest';
import { normalizeOrigin } from '../src/runtime/profile.js';
import { parseCommand, validateParams } from '../src/commands.js';
import { render, result } from '../src/runtime/output.js';
import { HttpClient } from '../src/runtime/http.js';
import { createServer } from 'node:http';

describe('strict local command contract', () => {
  it('normalizes HTTPS and explicit loopback origins', () => {
    expect(normalizeOrigin('https://EXAMPLE.com:443/')).toBe('https://example.com');
    expect(normalizeOrigin('http://[::1]:8000')).toBe('http://[::1]:8000');
  });
  it.each(['http://example.com', 'https://a/b', 'https://u:p@a', 'https://a?q=1', 'https://a#x', 'http://127.1', 'https://a/?', 'https://a/#', 'https://a/path/..'])('rejects unsafe origin %s', value => {
    expect(() => normalizeOrigin(value)).toThrow();
  });
  it('accepts only registered commands and validates integers', () => {
    expect(parseCommand(['project', 'get', '--id', '7']).params).toEqual({ id: 7 });
    expect(() => parseCommand(['project', 'create'])).toThrow();
    expect(() => validateParams('project.get', { id: '7' })).toThrow();
    expect(() => validateParams('project.get', { id: 0 })).toThrow();
    expect(() => validateParams('project.get', { id: 7, extra: true })).toThrow();
  });
  it('rejects duplicate flags, missing values and unsupported output', () => {
    for (const argv of [['--profile'], ['--json', '--format', 'table'], ['project', 'list', '--limit', '2', '--limit', '3'], ['project', 'list', '--format', 'xml']]) {
      expect(() => parseCommand(argv)).toThrow();
    }
  });
});

it('renders a human-readable table with column headers', () => {
  const table = render(result({ items: [{ id: 1, name: 'Project' }] }), 'table');
  expect(table).toContain('id | name');
  expect(table).toContain('1  | Project');
});

it('rejects redirects without forwarding bearer credentials to another HTTP origin', async () => {
  let leaked = false;
  const target = createServer((request, response) => { leaked = !!request.headers.authorization; response.end('{}'); });
  await new Promise<void>(resolve => target.listen(0, '127.0.0.1', resolve));
  const targetPort = (target.address() as { port: number }).port;
  const source = createServer((_, response) => { response.writeHead(302, { Location: `http://127.0.0.1:${targetPort}` }); response.end(); });
  await new Promise<void>(resolve => source.listen(0, '127.0.0.1', resolve));
  try {
    const port = (source.address() as { port: number }).port;
    await expect(new HttpClient(`http://127.0.0.1:${port}`).request('/redirect', undefined, 'secret')).rejects.toMatchObject({ code: 'REDIRECT_REJECTED' });
    expect(leaked).toBe(false);
  } finally { source.close(); target.close(); }
});

it('bounds a streaming response before the server finishes sending', async () => {
  const server = createServer((_, response) => {
    response.writeHead(200, { 'Content-Type': 'application/json' });
    response.write('x'.repeat(10_000_001));
  });
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  try {
    const port = (server.address() as { port: number }).port;
    await expect(new HttpClient(`http://127.0.0.1:${port}`, 500).request('/large')).rejects.toMatchObject({ code: 'RESPONSE_TOO_LARGE' });
  } finally { server.closeAllConnections(); server.close(); }
});
