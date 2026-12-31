import assert from "node:assert/strict";
import test from "node:test";
import { extractExamples } from "../check-ui-examples.mjs";

test("checks every TSX fence and preserves its original line number", () => {
  const doc = ["# Demo", "```tsx", "one", "```", "  ~~~ tsx  ", "two", "  ~~~~"].join("\r\n");
  assert.deepEqual(extractExamples(doc), ["\n\none", "\n".repeat(5) + "two"]);
});

test("ignores quoted examples inside a longer non-TSX fence", () => {
  assert.throws(() => extractExamples("````md\n```tsx\nexample\n```\n````"), /缺少 TSX/);
});

test("rejects an empty or unterminated example even after a valid one", () => {
  const first = "```tsx\none\n```\n";
  assert.throws(() => extractExamples(first + "~~~tsx\n   \n~~~"), /为空/);
  assert.throws(() => extractExamples(first + "````tsx\nbroken\n```"), /未关闭/);
});

test("includes quoted and list examples alongside a top-level block at original lines", () => {
  const doc = [
    "~~~tsx", "const a = 1;", "~~~",
    "> ```TSX title=quote.tsx", "> const b: string = 1;", "> ```",
    "1. Example", "", "    ~~~tsx", "    const c: string = 2;", "    ~~~",
  ].join("\n");
  assert.deepEqual(extractExamples(doc), [
    "\nconst a = 1;",
    "\n".repeat(4) + "const b: string = 1;",
    "\n".repeat(9) + "const c: string = 2;",
  ]);
});

test("reports incomplete nested blocks at their opening line and ignores fenced Markdown", () => {
  const first = "```tsx\none\n```\n";
  assert.throws(() => extractExamples(first + "> ~~~tsx\n>   \n> ~~~"), /:4 .*为空/);
  assert.throws(() => extractExamples(first + "    ~~~tsx\n    two"), /:4 .*未关闭/);
  const wrapped = "> ````md\n> ```tsx\n> example\n> ```\n> ````";
  assert.deepEqual(extractExamples(first + wrapped), ["\none"]);
});

test("rejects broken quotes before a new block and handles optional quote spacing", () => {
  const first = "~~~tsx\none\n~~~\n";
  assert.throws(() => extractExamples(first + "> ~~~md\n> text\n\n" + first), /:4 .*未关闭/);
  assert.deepEqual(extractExamples(">~~~tsx\n> one\n> ~~~"), ["\none"]);
});
