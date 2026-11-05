import { lazy, Suspense, useEffect, useRef, useState } from "react";
import { Alert, Button, Modal, Space, Spin } from "antd";
const PdfPreview = lazy(() =>
  import("./PdfPreview").catch(() => ({
    default: () => (
      <div className="file-preview-feedback">
        <Alert
          type="error"
          title="PDF 阅读器加载失败，请刷新页面后重试，或下载原文件查看。"
        />
      </div>
    ),
  })),
);

export type FilePreviewInfo = {
  name: string;
  content_type: string;
  size: number;
  preview_kind: "image" | "pdf" | "unsupported";
};

export function FilePreview({
  info,
  url,
  downloadUrl,
  loading,
  error,
  onClose,
  onRetry,
}: {
  info?: FilePreviewInfo;
  url?: string;
  downloadUrl?: string;
  loading: boolean;
  error?: string;
  onClose: () => void;
  onRetry: () => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [rotation, setRotation] = useState(0);
  const [original, setOriginal] = useState(false);
  const [renderFailed, setRenderFailed] = useState(false);
  const [imageLoaded, setImageLoaded] = useState(false);
  const body = useRef<HTMLDivElement>(null);
  const [viewport, setViewport] = useState({ width: 900, height: 600 });
  const [natural, setNatural] = useState({ width: 0, height: 0 });
  useEffect(() => {
    const element = body.current;
    if (!element) return;
    const update = () =>
      setViewport({ width: element.clientWidth, height: element.clientHeight });
    const observer = new ResizeObserver(update);
    observer.observe(element);
    update();
    return () => observer.disconnect();
  }, []);
  const rotated = rotation % 180 !== 0;
  const width = rotated ? natural.height : natural.width;
  const height = rotated ? natural.width : natural.height;
  const scale =
    (original
      ? 1
      : Math.min(
          1,
          Math.max(1, viewport.width - 32) / (width || 1),
          Math.max(1, viewport.height - 32) / (height || 1),
        )) * zoom;
  const ready = !!url && !error && !renderFailed;
  return (
    <Modal
      open
      title={
        <span className="file-preview-name">{info?.name || "文件预览"}</span>
      }
      footer={null}
      width={expanded ? "calc(100vw - 24px)" : 1100}
      className={`file-preview-modal${expanded ? " file-preview-expanded" : ""}`}
      onCancel={onClose}
      destroyOnHidden
    >
      <div className="file-preview-toolbar">
        <span className="file-preview-size">
          {info &&
            (info.size > 20 * 1024 * 1024
              ? "超过 20 MB"
              : `${(info.size / 1024).toLocaleString("zh-CN", { maximumFractionDigits: 1 })} KB`)}
        </span>
        <Space wrap size="small">
          {ready && info?.preview_kind === "image" && (
            <>
              <Button
                aria-label="缩小"
                size="small"
                disabled={zoom <= 0.25}
                onClick={() => setZoom((value) => Math.max(0.25, value - 0.25))}
              >
                缩小
              </Button>
              <span className="file-preview-scale">
                {Math.round(zoom * 100)}%
              </span>
              <Button
                aria-label="放大"
                size="small"
                disabled={zoom >= 4}
                onClick={() => setZoom((value) => Math.min(4, value + 0.25))}
              >
                放大
              </Button>
              <Button
                aria-label="旋转"
                size="small"
                onClick={() => setRotation((value) => (value + 90) % 360)}
              >
                旋转
              </Button>
              <Button
                size="small"
                onClick={() => {
                  setOriginal(!original);
                  setZoom(1);
                  setRotation(0);
                }}
              >
                {original ? "适应窗口" : "原始尺寸"}
              </Button>
            </>
          )}
          {ready && (
            <Button
              aria-label={expanded ? "退出全屏" : "全屏"}
              size="small"
              onClick={() => setExpanded(!expanded)}
            >
              {expanded ? "退出全屏" : "全屏"}
            </Button>
          )}
          {downloadUrl && (
            <Button size="small" href={downloadUrl}>
              下载原文件
            </Button>
          )}
        </Space>
      </div>
      <div
        ref={body}
        className={`file-preview-body${info?.preview_kind === "image" ? " file-preview-image-body" : ""}`}
      >
        {loading && (
          <div className="file-preview-feedback" role="status">
            <Spin />
            <p>正在加载文件…</p>
          </div>
        )}
        {(error || renderFailed) && (
          <div className="file-preview-feedback">
            <Alert
              type="error"
              showIcon
              title={error || "文件无法显示，请重试或下载原文件查看。"}
              action={<Button onClick={onRetry}>重试</Button>}
            />
          </div>
        )}
        {!loading && !error && info?.preview_kind === "unsupported" && (
          <div className="file-preview-feedback">
            <Alert
              type="info"
              showIcon
              title={
                info.size > 20 * 1024 * 1024
                  ? "文件超过 20 MB 预览上限，请下载原文件查看。"
                  : "该文件暂不支持在线预览，可下载原文件查看。"
              }
            />
          </div>
        )}
        {ready && info?.preview_kind === "image" && (
          <>
            {!imageLoaded && (
              <span className="file-preview-image-loading" role="status">
                正在显示图片…
              </span>
            )}
            <div className="file-preview-image-stage">
              <div
                className="file-preview-image-bounds"
                style={{ width: width * scale, height: height * scale }}
              >
                <img
                  src={url}
                  alt={info.name}
                  draggable={false}
                  style={{
                    width: natural.width * scale || undefined,
                    height: natural.height * scale || undefined,
                    transform: `translate(-50%, -50%) rotate(${rotation}deg)`,
                  }}
                  onLoad={(event) => {
                    setNatural({
                      width: event.currentTarget.naturalWidth,
                      height: event.currentTarget.naturalHeight,
                    });
                    setImageLoaded(true);
                  }}
                  onError={() => setRenderFailed(true)}
                />
              </div>
            </div>
          </>
        )}
        {ready && info?.preview_kind === "pdf" && (
          <Suspense
            fallback={
              <div className="file-preview-feedback" role="status">
                正在加载 PDF 阅读器…
              </div>
            }
          >
            <PdfPreview url={url!} name={info.name} />
          </Suspense>
        )}
      </div>
    </Modal>
  );
}
