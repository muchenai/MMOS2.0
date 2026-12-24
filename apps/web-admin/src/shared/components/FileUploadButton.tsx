import { useRef, type ChangeEvent, type RefObject } from "react";
import { DeleteOutlined, PaperClipOutlined, UploadOutlined } from "@ant-design/icons";
import { Button, Space, Typography } from "antd";

export type FileUploadButtonProps = {
  id?: string;
  ariaLabel?: string;
  accept?: string;
  disabled?: boolean;
  loading?: boolean;
  buttonText?: string;
  fileName?: string | null;
  placeholder?: string;
  clearable?: boolean;
  inputRef?: RefObject<HTMLInputElement | null>;
  onFileChange: (file: File | undefined, event: ChangeEvent<HTMLInputElement>) => void;
  onClear?: () => void;
};

/**
 * Ant Design Upload-styled single-file picker that hides the native browser
 * file input behind a standard Button + attachment display while keeping a
 * stable input element for synchronous validation, reset, and automated tests.
 */
export function FileUploadButton({
  id,
  ariaLabel,
  accept,
  disabled = false,
  loading = false,
  buttonText,
  fileName,
  placeholder,
  clearable = true,
  inputRef: externalRef,
  onFileChange,
  onClear,
}: FileUploadButtonProps) {
  const internalRef = useRef<HTMLInputElement>(null);
  const inputRef = externalRef ?? internalRef;
  const triggerText = buttonText ?? (fileName ? "重新选择文件" : "选择文件");

  return (
    <div className="ant-upload-wrapper">
      <input
        ref={inputRef}
        id={id}
        aria-label={ariaLabel}
        type="file"
        accept={accept}
        disabled={disabled}
        hidden
        style={{ display: "none" }}
        onChange={(event) => {
          onFileChange(event.target.files?.[0], event);
        }}
      />
      <Space wrap align="center" size={8}>
        <Button
          icon={<UploadOutlined aria-hidden />}
          disabled={disabled}
          loading={loading}
          onClick={() => inputRef.current?.click()}
        >
          {triggerText}
        </Button>
        {fileName ? (
          <Space size={4} align="center" style={{ maxWidth: "100%" }}>
            <PaperClipOutlined aria-hidden style={{ color: "var(--ant-color-text-secondary, #64748b)" }} />
            <Typography.Text style={{ overflowWrap: "anywhere" }}>{fileName}</Typography.Text>
            {clearable && onClear && !disabled && (
              <Button
                type="text"
                size="small"
                aria-label="清除已选文件"
                icon={<DeleteOutlined aria-hidden />}
                onClick={() => {
                  if (inputRef.current) inputRef.current.value = "";
                  onClear();
                }}
              />
            )}
          </Space>
        ) : placeholder ? (
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {placeholder}
          </Typography.Text>
        ) : null}
      </Space>
    </div>
  );
}
