import { useCallback, useEffect, useRef, useState } from "react";
import { Alert, App, Button, Checkbox, Modal, Spin, Table, Tag } from "antd";
import { useMutation } from "../projects/useResource";
import { PERMISSIONS_CHANGED_EVENT } from "../projects/permissions";
import { sourceApi, type CalendarAnnualPreview } from "./sourceApi";

const categoryMeta: Record<string, { label: string; color: string }> = {
  WEEKDAY: { label: "工作日", color: "blue" },
  WEEKEND: { label: "休息日", color: "default" },
  HOLIDAY: { label: "节假日", color: "green" },
  MAKEUP: { label: "调休上班", color: "orange" },
  MANUAL: { label: "人工维护", color: "purple" },
};

export function CompanyCalendarAutomation({ companyId, year, onApplied, onDenied }: {
  companyId: number; year: number; onApplied: () => void; onDenied: (error: Error) => void;
}) {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<CalendarAnnualPreview>();
  const [acknowledged, setAcknowledged] = useState(false);
  const [applying, setApplying] = useState(false);
  const [denied, setDenied] = useState<Error>();
  const previewGeneration = useRef(0);

  const closeModal = useCallback(() => {
    previewGeneration.current++;
    setOpen(false);
    setPreview(undefined);
    setAcknowledged(false);
    setApplying(false);
  }, []);

  const deny = useCallback((error: Error) => {
    closeModal();
    setDenied(error);
    onDenied(error);
  }, [closeModal, onDenied]);

  const mutation = useMutation(deny);
  const resetMutation = mutation.reset;

  useEffect(() => {
    const clearPreview = () => {
      closeModal();
      resetMutation();
    };
    window.addEventListener(PERMISSIONS_CHANGED_EVENT, clearPreview);
    return () => window.removeEventListener(PERMISSIONS_CHANGED_EVENT, clearPreview);
  }, [closeModal, resetMutation]);

  if (denied) return <Alert type="error" title={denied.message} />;

  const fetchPreview = () => {
    const generation = ++previewGeneration.current;
    setOpen(true);
    setApplying(false);
    void mutation.run(() => sourceApi.previewCalendar({ company_id: companyId, year }), (next) => {
      if (generation !== previewGeneration.current) return;
      setPreview(next);
      setAcknowledged(false);
    });
  };

  const applyPreview = () => {
    if (!preview) return;
    setApplying(true);
    void mutation.run(
      () => sourceApi.applyCalendar({ company_id: companyId, token: preview.token, confirm_history: acknowledged }),
      (saved) => {
        closeModal();
        resetMutation();
        void message.success?.(`已应用 ${saved.changed_count} 天，公司日历已更新`);
        onApplied();
      },
    ).finally(() => setApplying(false));
  };

  const handleCancel = () => {
    if (mutation.pending) return;
    closeModal();
    resetMutation();
  };

  return (
    <>
      <Button type="primary" disabled={mutation.pending} onClick={fetchPreview}>
        生成 {year} 年日历
      </Button>
      {open && (
        <Modal
          open
          title={`生成 ${year} 年日历`}
          width={680}
          destroyOnHidden
          mask={{ closable: !mutation.pending }}
          closable={!mutation.pending}
          onCancel={handleCancel}
          footer={preview ? [
            <Button key="cancel" disabled={mutation.pending} onClick={handleCancel}>取消</Button>,
            ...(mutation.error ? [<Button key="refresh" disabled={mutation.pending} onClick={fetchPreview}>重新获取</Button>] : []),
            <Button
              key="apply"
              type="primary"
              disabled={mutation.pending || preview.changed_count === 0 || (preview.historical_effects && !acknowledged)}
              loading={mutation.pending && applying}
              onClick={applyPreview}
            >
              确认应用
            </Button>,
          ] : [
            <Button key="close" disabled={mutation.pending} onClick={handleCancel}>关闭</Button>,
            ...(mutation.error ? [<Button key="retry" type="primary" loading={mutation.pending} onClick={fetchPreview}>重新获取</Button>] : []),
          ]}
        >
        <div className="cal-modal-body">
          {mutation.error && <Alert type="error" showIcon title={mutation.error.message} />}
          {!preview && mutation.pending && (
            <div className="cal-modal-loading">
              <Spin />
            </div>
          )}
          {preview && (
            <>
              {preview.changed_count === 0 ? (
                <Alert type="success" showIcon title={`${year} 年日历已是最新，无需更新`} />
              ) : (
                <div className="cal-modal-summary">
                  <span>将更新 <strong>{preview.changed_count}</strong> 天</span>
                  {preview.manual_count > 0 && <span>保留人工 <strong>{preview.manual_count}</strong> 天</span>}
                  {preview.affected_months.length > 0 && <span>涉及月份：{preview.affected_months.join("、")}</span>}
                </div>
              )}
              {preview.historical_effects && (
                <Checkbox
                  checked={acknowledged}
                  disabled={mutation.pending}
                  onChange={(event) => setAcknowledged(event.target.checked)}
                >
                  确认影响历史周报并重新计算
                </Checkbox>
              )}
              {preview.changes.length > 0 && (
                <Table
                  rowKey="day"
                  size="small"
                  scroll={{ x: 460 }}
                  pagination={{ pageSize: 10, showSizeChanger: false }}
                  dataSource={preview.changes}
                  columns={[
                    { title: "日期", dataIndex: "day", width: 120 },
                    {
                      title: "原状态",
                      dataIndex: "previous",
                      width: 96,
                      render: (value: boolean | null) => (
                        <Tag color={value === null ? "orange" : value ? "blue" : "default"}>
                          {value === null ? "未登记" : value ? "工作日" : "休息日"}
                        </Tag>
                      ),
                    },
                    {
                      title: "调整后",
                      dataIndex: "category",
                      width: 112,
                      render: (value: string) => {
                        const meta = categoryMeta[value];
                        return meta ? <Tag color={meta.color}>{meta.label}</Tag> : value;
                      },
                    },
                    {
                      title: "节假日",
                      dataIndex: "holiday_name",
                      render: (value?: string) => value || "—",
                    },
                  ]}
                />
              )}
            </>
          )}
        </div>
      </Modal>
      )}
    </>
  );
}
