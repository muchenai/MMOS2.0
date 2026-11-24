import { createHash } from 'node:crypto';
import { homedir } from 'node:os';
import { join, resolve } from 'node:path';
import type { IncomingMessage } from 'node:http';
import react from '@vitejs/plugin-react';
import { defineConfig, type Plugin } from 'vite';
import { DemoStore } from './preview/demoStore';
import { masterProjects } from './preview/demoRoutes';
import { isRow, type Row } from './preview/contractSamples';

async function requestBody(req: IncomingMessage): Promise<Row> {
  const chunks: Buffer[] = [];
  let length = 0;
  for await (const chunk of req) {
    const part = Buffer.from(chunk);
    length += part.length;
    if (length > 16 * 1024 * 1024) throw new RangeError('本地演示附件上限为 16 MB');
    chunks.push(part);
  }
  if (!length) return {};
  const raw = Buffer.concat(chunks),
    type = req.headers['content-type'] ?? '';
  if (type.includes('application/json')) {
    const value = JSON.parse(raw.toString('utf8'));
    return isRow(value) ? value : { items: value };
  }
  if (type.includes('multipart/form-data')) {
    const form = await new Response(raw, { headers: { 'Content-Type': type } }).formData();
    return Object.fromEntries(
      [...form].map(([k, v]) => [k, typeof v === 'string' ? v : { name: v.name, size: v.size, type: v.type }]),
    );
  }
  if (type.includes('application/x-www-form-urlencoded'))
    return Object.fromEntries(new URLSearchParams(raw.toString('utf8')));
  return { size: length };
}

export function interactiveDemo(file?: string): Plugin {
  // Independent preview ports keep separate local state when opened together.
  return {
    name: 'mmos-local-interactive-demo',
    apply: 'serve',
    configureServer(server) {
      const port = server.config.server.port;
      const store = new DemoStore(file && (port === 4175 ? file : join(file, '..', 'state-' + port + '.json')));
      server.middlewares.use(async (req, res, next) => {
        const url = new URL(req.url ?? '/', 'http://127.0.0.1');
        const doc = /^\/demo-documents\/(\d+)$/.exec(url.pathname);
        if (doc && req.method === 'GET') {
          const p = masterProjects.find(project => project.project_id === Number(doc[1]));
          res.statusCode = p ? 200 : 404;
          res.setHeader('Content-Type', 'text/plain; charset=utf-8');
          res.end(p ? [p.project_name + ' · 项目管理文档（模拟）', p.project_code, '项目经理：' + p.pm_name,
            '交付范围：' + p.business_type, '计划周期：' + p.started_on + ' 至 ' + p.ended_on,
            '按日登记产量，每批抽检 10%，争议样本单独复核后提交客户。'].join('\n') : '项目不存在');
          return;
        }
        if (!url.pathname.startsWith('/api/')) return next();
        res.setHeader('Cache-Control', 'no-store');
        const method = req.method ?? 'GET';
        if (!['GET', 'HEAD'].includes(method)) {
          const host = req.headers.host,
            origin = req.headers.origin;
          if (
            !host ||
            !/^(127\.0\.0\.1|localhost)(:\d+)?$/.test(host) ||
            (origin && origin !== 'http://' + host) ||
            req.headers['sec-fetch-site'] === 'cross-site'
          ) {
            res.statusCode = 403;
            res.end();
            return;
          }
        }
        try {
          const body = method === 'GET' || method === 'HEAD' ? {} : await requestBody(req);
          const result = store.dispatch(method === 'HEAD' ? 'GET' : method, url, body);
          res.statusCode = result.status;
          res.setHeader('Content-Type', result.type ?? 'application/json; charset=utf-8');
          for (const [k, v] of Object.entries(result.headers ?? {})) res.setHeader(k, v);
          res.end(
            method === 'HEAD'
              ? undefined
              : result.type
                ? (result.body as Buffer | string)
                : JSON.stringify(result.body),
          );
        } catch (error) {
          res.statusCode = error instanceof SyntaxError ? 400 : error instanceof RangeError ? 413 : 500;
          res.end(JSON.stringify({ detail: error instanceof Error ? error.message : '本地演示请求失败' }));
        }
      });
    },
    transformIndexHtml() {
      return [
        {
          tag: 'aside',
          attrs: {
            'aria-label': '本地模拟预览',
            style:
              'padding:6px 16px;border-bottom:1px solid #d9e4ed;font:13px/1.5 system-ui;color:#324b60;background:#f5f9fc',
          },
          children: '本地模拟预览 · 虚拟数据 · 提交仅保存在本机',
          injectTo: 'body-prepend',
        },
      ];
    },
  };
}
const workspace = createHash('sha256').update(resolve(__dirname, '../..')).digest('hex').slice(0, 12);
const file = join(process.env.LOCALAPPDATA ?? homedir(), 'MMOS', 'preview', workspace, 'state.json');
export default defineConfig({
  envDir: false,
  define: { __MMOS_BUILD__: JSON.stringify({ revision: 'local-demo', builtAt: '2026-11-23T09:30:00Z' }) },
  plugins: [interactiveDemo(file), react()],
  server: { host: '127.0.0.1', port: 4175, strictPort: true, cors: false },
});
