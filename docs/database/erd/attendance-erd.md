# 考勤管理ER图

```mermaid
erDiagram
  hr_employment ||--o{ time_employee_shift_assignment : 排班
  time_shift ||--o{ time_employee_shift_assignment : 使用
  integration_sync_batch ||--o{ time_punch_raw : 同步
  hr_employment o|--o{ time_punch_raw : 匹配
  hr_employment ||--o{ time_daily_result : 每日计算
  time_shift o|--o{ time_daily_result : 规则
  time_daily_result ||--o{ time_exception : 异常
  time_daily_result ||--o{ time_manual_adjustment : 调整
  hr_employment ||--o{ time_leave_record : 请假
  hr_employment ||--o{ time_overtime_record : 加班
  hr_employment ||--o{ time_correction_record : 补卡
  hr_employment ||--o{ time_monthly_summary : 月汇总
  time_monthly_summary {
    bigint id PK
    uuid employment_id FK
    date month UK
    varchar status
    char source_hash
  }
```
