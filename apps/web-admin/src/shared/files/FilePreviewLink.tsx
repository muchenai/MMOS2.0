import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Button } from "antd";
import { FilePreview, type FilePreviewInfo } from "@mmos/ui";
import { erpApi, AUTH_EXPIRED_EVENT } from "../api/client";
import { PERMISSIONS_CHANGED_EVENT } from "../../features/projects/permissions";

type FileReference =
  | { fileId: number; planId?: never; attachmentId?: never }
  | { fileId?: never; planId: number; attachmentId: number };
type Props = FileReference & { label?: ReactNode };
type PreviewState = {
  loading: boolean;
  info?: FilePreviewInfo;
  url?: string;
  error?: string;
};

class FileReadError extends Error {
  readonly status: number;
  constructor(status: number) {
    super(String(status));
    this.status = status;
  }
}
function errorMessage(error: unknown) {
  if (error instanceof FileReadError) {
    if (error.status === 401) return "登录已失效，请重新登录。";
    if (error.status === 403) return "当前无权查看此文件。";
    if (error.status === 404) return "文件不存在或已不可访问。";
    if (error.status === 409) return "文件暂不可用，请刷新后重试。";
    if (error.status === 422)
      return "文件不支持预览或内容损坏，可下载原文件查看。";
  }
  return "文件加载失败，请重试。";
}

function PreviewSession({
  fileId,
  planId,
  attachmentId,
  onClose,
}: FileReference & { onClose: () => void }) {
  const [revision, setRevision] = useState(0);
  const [state, setState] = useState<PreviewState>({ loading: true });
  const downloadUrl =
    fileId !== undefined
      ? `/api/v1/integrations/files/${fileId}/download`
      : `/api/v1/integrations/project-incentives/plans/${planId}/attachments/${attachmentId}`;
  useEffect(() => {
    const controller = new AbortController();
    let objectUrl: string | undefined;
    let info: FilePreviewInfo | undefined;
    const invalidate = () => {
      controller.abort();
      onClose();
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
    window.addEventListener(AUTH_EXPIRED_EVENT, invalidate);
    async function load() {
      try {
        const descriptor =
          fileId !== undefined
            ? await erpApi.GET("/api/v1/integrations/files/{file_id}/info", {
                params: { path: { file_id: fileId } },
                signal: controller.signal,
              })
            : await erpApi.GET(
                "/api/v1/integrations/project-incentives/plans/{plan_id}/attachments/{attachment_id}/info",
                {
                  params: {
                    path: { plan_id: planId!, attachment_id: attachmentId! },
                  },
                  signal: controller.signal,
                },
              );
        if (controller.signal.aborted) return;
        if (!descriptor.response.ok || !descriptor.data)
          throw new FileReadError(descriptor.response.status);
        info = descriptor.data;
        if (info.preview_kind === "unsupported") {
          setState({ loading: false, info });
          return;
        }
        if (info.size > 20 * 1024 * 1024) throw new FileReadError(422);
        setState({ loading: true, info });
        const content =
          fileId !== undefined
            ? await erpApi.GET("/api/v1/integrations/files/{file_id}/preview", {
                params: { path: { file_id: fileId } },
                signal: controller.signal,
                parseAs: "blob",
              })
            : await erpApi.GET(
                "/api/v1/integrations/project-incentives/plans/{plan_id}/attachments/{attachment_id}/preview",
                {
                  params: {
                    path: { plan_id: planId!, attachment_id: attachmentId! },
                  },
                  signal: controller.signal,
                  parseAs: "blob",
                },
              );
        if (controller.signal.aborted) return;
        if (!content.response.ok)
          throw new FileReadError(content.response.status);
        if (
          !(content.data instanceof Blob) ||
          content.data.size > 20 * 1024 * 1024 ||
          ![
            "image/png",
            "image/jpeg",
            "image/webp",
            "application/pdf",
          ].includes(content.data.type) ||
          content.data.type !== info.content_type
        )
          throw new FileReadError(422);
        objectUrl = URL.createObjectURL(content.data);
        setState({ loading: false, info, url: objectUrl });
      } catch (error) {
        if (controller.signal.aborted) return;
        const denied =
          error instanceof FileReadError &&
          [401, 403, 404, 409].includes(error.status);
        setState({
          loading: false,
          info: denied ? undefined : info,
          error: errorMessage(error),
        });
      }
    }
    void load();
    return () => {
      controller.abort();
      window.removeEventListener(PERMISSIONS_CHANGED_EVENT, invalidate);
      window.removeEventListener(AUTH_EXPIRED_EVENT, invalidate);
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [fileId, planId, attachmentId, revision, onClose]);
  return (
    <FilePreview
      key={revision}
      {...state}
      downloadUrl={state.info ? downloadUrl : undefined}
      onClose={onClose}
      onRetry={() => {
        setState({ loading: true });
        setRevision((value) => value + 1);
      }}
    />
  );
}

export function FilePreviewLink(props: Props) {
  const [open, setOpen] = useState(false);
  const close = useCallback(() => setOpen(false), []);
  const identity =
    props.fileId !== undefined
      ? `file:${props.fileId}`
      : `incentive:${props.planId}:${props.attachmentId}`;
  return (
    <>
      <Button
        type="link"
        size="small"
        style={{
          paddingInline: 0,
          height: "auto",
          whiteSpace: "normal",
          textAlign: "left",
          overflowWrap: "anywhere",
        }}
        onClick={() => setOpen(true)}
      >
        {props.label || "查看附件"}
      </Button>
      {open && <PreviewSession key={identity} {...props} onClose={close} />}
    </>
  );
}
