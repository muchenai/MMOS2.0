import { useEffect, useRef, useState } from "react";
import { Alert, Button, InputNumber, Space, Spin } from "antd";
import {
  getDocument,
  GlobalWorkerOptions,
  type PDFDocumentProxy,
  type RenderTask,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import { pdfAssets } from "./pdfAssets.js";

GlobalWorkerOptions.workerSrc = workerUrl;

class PdfResourceLoader {
  async fetch({ kind, filename }: { kind: string; filename: string }) {
    const directories: Record<string, string> = {
      cMapUrl: "cmaps",
      standardFontDataUrl: "standard_fonts",
      wasmUrl: "wasm",
    };
    const url =
      pdfAssets[
        `../../node_modules/pdfjs-dist/${directories[kind]}/${filename}`
      ];
    if (!url) throw new Error("PDF resource unavailable");
    // 读取随前端打包的 pdf.js 静态资源（cmap、字体、wasm），不是 ERP 接口。
    // eslint-disable-next-line no-restricted-globals
    const response = await fetch(url, { credentials: "same-origin" });
    if (!response.ok) throw new Error("PDF resource unavailable");
    return new Uint8Array(await response.arrayBuffer());
  }
}

function PdfPage({
  document,
  number,
  zoom,
  width,
  name,
}: {
  document: PDFDocumentProxy;
  number: number;
  zoom: number;
  width: number;
  name: string;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [status, setStatus] = useState("loading");
  useEffect(() => {
    let cancelled = false;
    let task: RenderTask | undefined;
    async function renderPage() {
      try {
        const page = await document.getPage(number);
        if (cancelled || !canvas.current) return;
        const original = page.getViewport({ scale: 1 });
        const scale =
          Math.min(1.5, Math.max(1, width - 32) / original.width) * zoom;
        const viewport = page.getViewport({ scale });
        const pixels = Math.min(
          window.devicePixelRatio || 1,
          2,
          Math.sqrt(16000000 / (viewport.width * viewport.height)),
        );
        canvas.current.width = Math.max(1, Math.floor(viewport.width * pixels));
        canvas.current.height = Math.max(
          1,
          Math.floor(viewport.height * pixels),
        );
        canvas.current.style.width = `${viewport.width}px`;
        canvas.current.style.height = `${viewport.height}px`;
        task = page.render({
          canvas: canvas.current,
          viewport,
          transform: [pixels, 0, 0, pixels, 0, 0],
        });
        await task.promise;
        if (!cancelled) setStatus("ready");
      } catch {
        if (!cancelled) setStatus("failed");
      }
    }
    void renderPage();
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [document, number, zoom, width]);
  return (
    <div className="file-preview-pdf-page">
      {status === "loading" && (
        <span role="status">正在渲染第 {number} 页…</span>
      )}
      {status === "failed" && (
        <Alert type="error" title="此页无法显示，可下载原文件查看。" />
      )}
      <canvas
        ref={canvas}
        role="img"
        aria-label={`${name}，第 ${number} 页`}
        data-rendered={status === "ready"}
      />
    </div>
  );
}

export default function PdfPreview({
  url,
  name,
}: {
  url: string;
  name: string;
}) {
  const [document, setDocument] = useState<PDFDocumentProxy>();
  const [failed, setFailed] = useState(false);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(1);
  const [width, setWidth] = useState(900);
  const frame = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const element = frame.current;
    if (!element) return;
    const update = () => setWidth(element.clientWidth);
    const observer = new ResizeObserver(update);
    observer.observe(element);
    update();
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    let active = true;
    const task = getDocument({
      url,
      useSystemFonts: true,
      enableXfa: false,
      useWorkerFetch: false,
      BinaryDataFactory: PdfResourceLoader,
    });
    task.promise.then(
      (result) => {
        if (active) setDocument(result);
      },
      () => {
        if (active) setFailed(true);
      },
    );
    return () => {
      active = false;
      void task.destroy().catch(() => {});
    };
  }, [url]);
  return (
    <div className="file-preview-pdf" ref={frame} title={`预览 ${name}`}>
      {!document && !failed && (
        <div className="file-preview-feedback" role="status">
          <Spin />
          <p>正在打开 PDF…</p>
        </div>
      )}
      {failed && (
        <div className="file-preview-feedback">
          <Alert type="error" title="PDF 无法显示，请重试或下载原文件查看。" />
        </div>
      )}
      {document && (
        <>
          <Space wrap className="file-preview-pdf-controls">
            <Button
              size="small"
              disabled={page === 1}
              onClick={() => setPage(page - 1)}
            >
              上一页
            </Button>
            <InputNumber
              aria-label="PDF 页码"
              size="small"
              min={1}
              max={document.numPages}
              precision={0}
              value={page}
              onChange={(value) => {
                if (value)
                  setPage(
                    Math.max(1, Math.min(document.numPages, Math.trunc(value))),
                  );
              }}
            />
            <span>共 {document.numPages} 页</span>
            <Button
              size="small"
              disabled={page === document.numPages}
              onClick={() => setPage(page + 1)}
            >
              下一页
            </Button>
            <Button
              aria-label="缩小 PDF"
              size="small"
              disabled={zoom <= 0.5}
              onClick={() => setZoom(Math.max(0.5, zoom - 0.25))}
            >
              缩小
            </Button>
            <span>{Math.round(zoom * 100)}%</span>
            <Button
              aria-label="放大 PDF"
              size="small"
              disabled={zoom >= 3}
              onClick={() => setZoom(Math.min(3, zoom + 0.25))}
            >
              放大
            </Button>
          </Space>
          <div className="file-preview-pdf-scroll">
            <PdfPage
              key={`${page}:${zoom}:${width}`}
              document={document}
              number={page}
              zoom={zoom}
              width={width}
              name={name}
            />
          </div>
        </>
      )}
    </div>
  );
}
