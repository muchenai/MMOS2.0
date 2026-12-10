import { useState } from "react";
import type { Dayjs } from "dayjs";
import { Alert, Button, Card, Checkbox, Form, InputNumber, Space, Tag } from "antd";
import { DatePicker } from "@mmos/ui";
import { useAttendanceTestClock } from "./context";

function beijing(value: string | null | undefined) {
  if (!value) return "—";
  return new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23" }).format(new Date(value));
}

export function AttendanceTestClockBanner() {
  const clock = useAttendanceTestClock();
  if (!clock?.data?.enabled || !clock.data.active) return null;
  return <Alert style={{ marginBottom: 16 }} type="warning" showIcon
    title={`${clock.data.mode === "BUSINESS" ? "业务" : "测试"}时钟生效中 · 出勤业务时间 ${beijing(clock.data.business_now)}（北京时间）`}
    description={clock.error || `固定业务时间仅影响出勤截止与跨月规则；真实时间 ${beijing(clock.data.expires_at)}（北京时间）到期恢复。${clock.data.mode === "BUSINESS" ? "当前提交会写入业务库。" : ""}`} />;
}

export function AttendanceTestClockPanel() {
  const clock = useAttendanceTestClock();
  const [value, setValue] = useState<Dayjs | null>(null);
  const [duration, setDuration] = useState<number | null>(120);
  const [notice, setNotice] = useState("");
  const [acknowledged, setAcknowledged] = useState(false);
  if (!clock?.data?.enabled) return null;
  const { data, pending } = clock;
  const business = data.mode === "BUSINESS";
  return <Card title={business ? "出勤业务时钟" : "出勤测试时钟"} extra={<Tag color={data.active ? "warning" : "default"}>{data.active ? "固定时间生效" : "真实时间"}</Tag>}>
    <Space orientation="vertical" style={{ width: "100%" }}>
      <div>真实时间（北京时间）：<strong>{beijing(data.real_now)}</strong></div>
      <div>业务时间（北京时间）：<strong>{beijing(data.business_now)}</strong></div>
      {data.active && <div>自动恢复时间（北京时间）：{beijing(data.expires_at)}</div>}
      <p>{business ? "当前连接业务库。固定时间影响本库所有人员的出勤日期、截止与跨月规则；恢复真实时间不会撤销已提交记录。登录、审批、离职撤权和系统时间不变。" : "仅供测试出勤截止与跨月规则。恢复真实时间不会删除或撤销已有出勤记录。"}</p>
      {clock.error && <Alert type="error" title={clock.error} action={<Button onClick={clock.refresh} disabled={pending}>重试读取</Button>} />}
      {notice && <Alert type="success" title={notice} />}
      {data.can_manage && <Form layout="vertical" onFinish={async () => {
        setNotice("");
        if (!value || (business && !acknowledged)) return;
        if (await clock.change({ business_now: `${value.format("YYYY-MM-DDTHH:mm:ss")}+08:00`, duration_minutes: duration!, revision: data.revision, ...(business ? { acknowledge_business_data: true } : {}) })) {
          setNotice("已启用固定业务时间，仅影响出勤规则。");
          setAcknowledged(false);
        }
      }}>
        <Form.Item label="固定业务时间（北京时间）" htmlFor="attendance-clock-time" required>
          <DatePicker
            id="attendance-clock-time"
            showTime
            format="YYYY-MM-DD HH:mm:ss"
            placeholder="请选择北京时间"
            value={value}
            onChange={setValue}
            disabled={pending}
            style={{ width: 280, maxWidth: "100%" }}
          />
        </Form.Item>
        <Form.Item label="持续分钟数（1–120）" htmlFor="attendance-clock-duration" required>
          <InputNumber id="attendance-clock-duration" min={1} max={120} precision={0} value={duration} onChange={setDuration} disabled={pending} />
        </Form.Item>
        {business && <Form.Item><Checkbox checked={acknowledged} disabled={pending} onChange={event => setAcknowledged(event.target.checked)}>我确认出勤记录将写入当前业务库，恢复时间不会撤销记录</Checkbox></Form.Item>}
        <Space wrap>
          <Button type="primary" htmlType="submit" loading={pending} disabled={pending || !value || !duration || duration < 1 || duration > 120 || (business && !acknowledged)}>启用固定时间</Button>
          <Button disabled={pending || !data.active} onClick={async () => {
            setNotice("");
            if (await clock.change({ revision: data.revision })) setNotice("已恢复真实时间，已有出勤记录保留。");
          }}>恢复真实时间</Button>
        </Space>
      </Form>}
    </Space>
  </Card>;
}
