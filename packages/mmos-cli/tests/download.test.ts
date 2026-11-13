import { afterEach, expect, it } from 'vitest';
import { createServer, type Server } from 'node:http';
import { mkdtemp, readFile, readdir, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { downloadFile } from '../src/runtime/download.js';
let server:Server;
let directory:string;
afterEach(async () => { server?.closeAllConnections(); server?.close(); if(directory) await rm(directory,{recursive:true,force:true}); });
async function setup(handler:Parameters<typeof createServer>[0]) {
 directory=await mkdtemp(join(tmpdir(),'mmos-download-'));
 server=createServer(handler);
 await new Promise<void>(resolve=>server.listen(0,'127.0.0.1',resolve));
 return `http://127.0.0.1:${(server.address() as {port:number}).port}`;
}
it('streams bytes to the explicit Chinese path and ignores hostile server filename', async()=>{
 const origin=await setup((_req,res)=>{res.writeHead(200,{'Content-Type':'application/octet-stream','Content-Disposition':'attachment; filename="../escape"'});res.end('中文');});
 const output=join(directory,'中文.txt');
 await downloadFile(origin,'/file','secret',output);
 expect(await readFile(output,'utf8')).toBe('中文');
 expect(await readdir(directory)).toEqual(['中文.txt']);
});
it('preserves existing files unless overwrite is explicit',async()=>{
 const origin=await setup((_req,res)=>res.end('new'));
 const output=join(directory,'file'); await writeFile(output,'old');
 await expect(downloadFile(origin,'/file','secret',output)).rejects.toMatchObject({code:'OUTPUT_EXISTS'});
 expect(await readFile(output,'utf8')).toBe('old');
 await downloadFile(origin,'/file','secret',output,true);
 expect(await readFile(output,'utf8')).toBe('new');
});
it('cleans temporary files on oversize, redirects and idle timeouts',async()=>{
 const origin=await setup((req,res)=>{
  if(req.url==='/large'){res.setHeader('Content-Length','100000001');res.end();}
  else if(req.url==='/redirect'){res.writeHead(302,{Location:'https://example.com'});res.end();}
  else {res.writeHead(200);res.write('start');}
 });
 for(const [path,code] of [['/large','FILE_TOO_LARGE'],['/redirect','REDIRECT_REJECTED'],['/idle','DOWNLOAD_TIMEOUT']]) {
 await expect(downloadFile(origin,path,'secret',join(directory,'file'),false,{connect:100,idle:20,total:200})).rejects.toMatchObject({code});
 expect(await readdir(directory)).toEqual([]);
 }
});
it('fails safely on truncated bytes, path traversal and total timeout', async () => {
  const origin = await setup((req, res) => {
    if (req.url === '/truncated') {
      res.writeHead(200, { 'Content-Length': '20' });
      res.flushHeaders();
      res.end('short');
    } else {
      res.writeHead(200);
      const interval = setInterval(() => res.write('x'), 5);
      res.on('close', () => clearInterval(interval));
    }
  });
  await expect(downloadFile(origin, '/file', 'secret', directory + '/../escape')).rejects.toMatchObject({ code: 'INVALID_OUTPUT_PATH' });
  await expect(downloadFile(origin, '/truncated', 'secret', join(directory, 'file'), false, { connect: 100, idle: 20, total: 200 })).rejects.toMatchObject({ exitCode: 6 });
  await expect(downloadFile(origin, '/continuous', 'secret', join(directory, 'file'), false, { connect: 100, idle: 100, total: 30 })).rejects.toMatchObject({ code: 'DOWNLOAD_TIMEOUT' });
  expect(await readdir(directory)).toEqual([]);
});

it.each([
  { meta: { request_id: 'request', contract_version: '2' } },
  { meta: { request_id: 7, contract_version: '1' } },
  { error: { code: 'not-stable', hint: 'failure' } },
])('rejects malformed download error envelope %j', async invalid => {
  const origin = await setup((_request, response) => {
    response.writeHead(403, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({
      ok: false,
      meta: { request_id: 'request', contract_version: '1' },
      error: { code: 'SCOPE_DENIED', hint: 'failure' },
      ...invalid,
    }));
  });
  await expect(downloadFile(origin, '/file', 'secret', join(directory, 'output'))).rejects.toMatchObject({ code: 'PROTOCOL_MISMATCH', exitCode: 6 });
});
it.each([[400, 2], [401, 3], [403, 4], [409, 5], [429, 6], [500, 6]])('maps download status %i to exit %i', async (status, exitCode) => {
  const origin = await setup((_request, response) => {
    response.writeHead(status, { 'Content-Type': 'application/json' });
    response.end(JSON.stringify({ ok: false, meta: { request_id: 'request', contract_version: '1' }, error: { code: 'DOMAIN_FAILURE', hint: 'failure' } }));
  });
  await expect(downloadFile(origin, '/file', 'secret', join(directory, 'output'))).rejects.toMatchObject({ code: 'DOMAIN_FAILURE', exitCode });
});
