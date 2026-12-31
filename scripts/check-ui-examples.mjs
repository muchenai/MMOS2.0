// Compile the guide against the real web-admin config and @mmos/ui without running Markdown.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const app = join(root, "apps/web-admin");
const guide = "docs/standards/frontend/ui-standards.md";

// Match the same quote and list prefixes as the standards check in static_checks.py.
const fenceOpen = /^((?:[ \t]*>)*)([ \t]*(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)?)(`{3,}|~{3,})(.*)$/;

export function extractExamples(markdown) {
  const lines = markdown.split(/\r?\n/);
  const sources = [];
  for (let i = 0; i < lines.length; i++) {
    const opening = fenceOpen.exec(lines[i]);
    if (!opening) continue;
    const [, quote, indent, fence, info] = opening;
    const depth = quote.split(">").length - 1;
    const width = Math.max(indent.length, depth ? 1 : 0);
    const prefix = new RegExp(`^(?:[ \\t]*>){${depth}}[ \\t]{0,${width}}`);
    const closing = new RegExp("^ {0,3}" + fence[0] + "{" + fence.length + ",}\\s*$");
    const start = ++i;
    const body = [];
    const unclosed = `${guide}:${start} 示例代码块未关闭`;
    for (; i < lines.length; i++) {
      const match = prefix.exec(lines[i]);
      if (!match) throw new Error(unclosed);
      const line = lines[i].slice(match[0].length);
      if (closing.test(line)) break;
      body.push(line);
    }
    if (i === lines.length) throw new Error(unclosed);
    if (info.trim().split(/\s+/)[0].toLowerCase() !== "tsx") continue;
    const code = body.join("\n");
    if (!code.trim()) throw new Error(`${guide}:${start} TSX 示例为空`);
    sources.push("\n".repeat(start) + code);
  }
  if (!sources.length) throw new Error(guide + " 缺少 TSX 示例");
  return sources;
}

if (import.meta.main) {
  const examples = extractExamples(readFileSync(join(root, guide), "utf8"));
  const ts = createRequire(join(app, "package.json"))("typescript");
  const configFile = join(app, "tsconfig.app.json");
  const config = ts.getParsedCommandLineOfConfigFile(configFile, {}, {
    ...ts.sys,
    onUnRecoverableConfigFileDiagnostic(error) { throw new Error(String(error.messageText)); },
  });
  const host = ts.createCompilerHost(config.options);
  const read = host.readFile.bind(host);
  const sources = new Map(examples.map((text, i) => [join(app, "src", "guide-" + i + ".tsx"), text]));
  host.readFile = path => sources.get(resolve(path)) ?? read(path);
  const program = ts.createProgram([...config.fileNames, ...sources.keys()], config.options, host);
  const errors = [...config.errors, ...program.getOptionsDiagnostics()];
  for (const path of sources.keys()) {
    const file = program.getSourceFile(path);
    if (!file) throw new Error("无法加载 " + path);
    errors.push(...program.getSyntacticDiagnostics(file), ...program.getSemanticDiagnostics(file));
  }
  if (errors.length) {
    console.error(guide, ts.formatDiagnosticsWithColorAndContext(errors, host));
    process.exitCode = 1;
  } else {
    console.log(guide, "TSX blocks checked:", examples.length);
  }
}
