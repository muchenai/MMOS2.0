import { useCallback, useEffect, useState } from "react";
import { Alert, Button, Input, Space, Steps } from "antd";
import { DatePicker } from "@mmos/ui";
import dayjs from "dayjs";
import { useResource } from "../projects/useResource";
import { ApiError } from "../projects/api";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { ResourceState } from "../projects/ResourceState";
import { createIdempotencyKey } from "../../shared/api/idempotencyKey";
import { attendanceApi } from "./api";
import { useBatchMutation } from "./useBatchMutation";
import { AttendanceBatchDetail } from "./AttendanceBatchDetail";
import "./attendance.css";
import { useAttendanceClockRefresh } from "../attendance-test-clock/context";

export function AttendanceBatchSubmit({
  onCreated,
  onConfirmed,
  onDenied,
  navigate,
}: {
  onCreated: () => void;
  onConfirmed: () => void;
  onDenied: (error: Error) => void;
  navigate: (path: string) => void;
}) {
  const [url, setUrl] = useState(""),
    [chosenMonth, setMonth] = useState(""),
    [nonce, setNonce] = useState(createIdempotencyKey),
    [id, setId] = useState<number>(),
    [confirmed, setConfirmed] = useState(false),
    [revoked, setRevoked] = useState(false),
    [validation, setValidation] = useState("");
  const caps = useResource(
    useCallback(
      (signal: AbortSignal) => attendanceApi.capabilities(signal),
      [],
    ),
    { refreshOnPermissionsChanged: true, preserveDataOnReload: true },
  );
  useAttendanceClockRefresh(caps.reload);
  const mutation = useBatchMutation((error) => {
    setRevoked(true);
    setUrl("");
    setId(undefined);
    onDenied(error);
  });
  useEffect(() => {
    const clear = () => {
      setRevoked(true);
      setUrl("");
      setId(undefined);
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clear);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clear);
  }, []);
  useEffect(() => {
    if (
      caps.error instanceof ApiError &&
      [401, 403, 404].includes(caps.error.status)
    )
      onDenied(caps.error);
  }, [caps.error, onDenied]);
  const change = () => {
    setId(undefined);
    setConfirmed(false);
    setNonce(createIdempotencyKey());
    setValidation("");
  };
  if (!chosenMonth && caps.data?.selectable_months[0]) setMonth(caps.data.selectable_months[0]);
  if (revoked)
    return <Alert type="warning" title="权限已变化，请重新打开提报。" />;
  if (!caps.data)
    return <ResourceState error={caps.error} reload={caps.reload} />;
  if (!caps.data.can_submit)
    return <Alert type="warning" title="当前无提报权限。" />;
  const month = chosenMonth || caps.data.selectable_months[0];
  return (
    <Space orientation="vertical" className="attendance-batch">
      <Steps
        size="small"
        current={confirmed ? 2 : id ? 1 : 0}
        items={[
          { title: "读取整表" },
          { title: "核对并确认" },
          { title: "项目结果" },
        ]}
      />
      <p>
        选择统计月并粘贴指定子表链接。按项目编号匹配，确认后各项目分别生效或交
        HR 审核。
      </p>
      <div className="attendance-batch-source">
        <label>
          提报月份
          <DatePicker
            aria-label="提报月份"
            picker="month"
            format="YYYY-MM"
            allowClear={false}
            value={dayjs(month)}
            disabled={mutation.pending}
            disabledDate={(value) =>
              !caps.data!.selectable_months.includes(value.format("YYYY-MM"))
            }
            onChange={(value) => {
              if (value) {
                setMonth(value.format("YYYY-MM"));
                change();
              }
            }}
          />
        </label>
        <label>
          飞书出勤表格链接
          <Input
            aria-label="飞书出勤表格链接"
            value={url}
            disabled={mutation.pending}
            placeholder="粘贴包含 sheet 参数的飞书 Sheets 链接"
            onChange={(event) => {
              setUrl(event.target.value);
              change();
            }}
          />
        </label>
        <Button
          aria-label="解析出勤表"
          loading={mutation.pending}
          disabled={mutation.pending || !caps.data.selectable_months.includes(month)}
          onClick={() => {
            try {
              if (!new URL(url).searchParams.get("sheet")) throw new Error();
            } catch {
              setValidation("请提供包含 sheet 参数的飞书 Sheets 子表链接");
              return;
            }
            setValidation("");
            void mutation.run(
              () =>
                attendanceApi.createBatch({
                  month,
                  source_url: url.trim(),
                  idempotency_key: nonce,
                }),
              (value) => {
                setId(value.id);
                setConfirmed(false);
                setNonce(createIdempotencyKey());
                onCreated();
              },
            );
          }}
        >
          解析出勤表
        </Button>
      </div>
      {!caps.data.selectable_months.includes(month) && <Alert type="warning" title="当前月份已不可提报，请重新选择月份。" />}
      {(validation || mutation.error) && (
        <Alert type="error" title={validation || mutation.error} />
      )}
      {id && (
        <AttendanceBatchDetail
          key={id}
          id={id}
          navigate={navigate}
          onConfirmed={() => {
            setConfirmed(true);
            onConfirmed();
          }}
          onDenied={(error) => {
            setRevoked(true);
            setId(undefined);
            setUrl("");
            onDenied(error);
          }}
        />
      )}
    </Space>
  );
}
