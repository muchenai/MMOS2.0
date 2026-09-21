# 合同、验收、开票和回款ER图

```mermaid
erDiagram
  crm_customer ||--o{ contract_contract : 签订
  contract_contract ||--o{ contract_revision : 版本
  contract_contract ||--o{ contract_project_link : 关联
  project_project ||--o{ contract_project_link : 关联
  contract_contract ||--o{ acceptance_acceptance : 分批验收
  project_project ||--o{ acceptance_acceptance : 项目验收
  acceptance_acceptance ||--o{ acceptance_item : 验收明细
  acceptance_acceptance ||--o{ finance_invoice_application : 分次开票
  finance_invoice_application ||--o{ finance_invoice : 发票
  finance_invoice o|--o{ finance_receivable : 应收
  finance_receipt ||--o{ finance_receipt_allocation : 核销
  finance_receivable ||--o{ finance_receipt_allocation : 被核销
  finance_invoice o|--o{ finance_invoice : 红冲原票
  finance_financial_adjustment o|--o{ finance_financial_adjustment : 反冲链
  finance_receivable {
    bigint id PK
    varchar receivable_no UK
    bigint project_id FK
    bigint invoice_id FK
    decimal original_amount
    decimal settled_amount
    decimal outstanding_amount
  }
```
