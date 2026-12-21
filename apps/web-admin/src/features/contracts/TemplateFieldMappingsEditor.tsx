import { useState } from 'react';
import { Button, Input, Select, Switch, Table, Tag, Typography } from 'antd';
import {
  CERTIFICATE_LOCKED_SYSTEM_VARS,
  type TemplateFieldMappingItem,
} from './templateFieldMappings';

export function TemplateFieldMappingsEditor({
  value,
  onChange,
  lockedSystemVars = CERTIFICATE_LOCKED_SYSTEM_VARS,
  allowApplicationSource = true,
  allowAddCustom = true,
  disabled = false,
}: {
  value: TemplateFieldMappingItem[];
  onChange: (next: TemplateFieldMappingItem[]) => void;
  lockedSystemVars?: ReadonlySet<string>;
  allowApplicationSource?: boolean;
  allowAddCustom?: boolean;
  disabled?: boolean;
}) {
  const [newVarName, setNewVarName] = useState('');

  const sourceOptions = [
    { value: 'system', label: '系统主档' },
    { value: 'computed', label: '系统自动计算' },
    ...(allowApplicationSource ? [{ value: 'application', label: '证明申请单' }] : []),
    { value: 'manual', label: '发单人工填写' },
  ];

  function patchRow(varName: string, patch: Partial<TemplateFieldMappingItem>) {
    onChange(value.map(item => (item.var === varName ? { ...item, ...patch } : item)));
  }

  function handleAddCustom() {
    const clean = newVarName.trim();
    if (!clean) return;
    if (value.some(item => item.var === clean)) return;
    onChange([
      ...value,
      {
        var: clean,
        source: 'manual',
        resolver_key: '',
        required: true,
        default_value: '',
        empty_display: '',
        format: '',
      },
    ]);
    setNewVarName('');
  }

  function handleRemoveCustom(varName: string) {
    onChange(value.filter(item => item.var !== varName));
  }

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
        配置每个占位符的数据来源、是否必填、默认值、空值展示与格式；核心身份与公司主体字段已锁定为受控来源，防止误改。
      </Typography.Text>
      <Table<TemplateFieldMappingItem>
        rowKey="var"
        size="small"
        pagination={false}
        scroll={{ x: 'max-content' }}
        dataSource={value}
        locale={{ emptyText: '暂无占位变量映射' }}
        columns={[
          {
            title: '占位变量',
            dataIndex: 'var',
            width: 150,
            render: (v: string) => (
              <Tag color={lockedSystemVars.has(v) ? 'geekblue' : 'blue'}>{`{{${v}}}`}</Tag>
            ),
          },
          {
            title: '数据来源',
            dataIndex: 'source',
            width: 145,
            render: (src: TemplateFieldMappingItem['source'], row) => {
              const locked = lockedSystemVars.has(row.var);
              return (
                <Select
                  aria-label={`来源-${row.var}`}
                  size="small"
                  style={{ width: 130 }}
                  disabled={disabled || locked}
                  value={src}
                  options={sourceOptions}
                  onChange={nextSrc => patchRow(row.var, { source: nextSrc })}
                />
              );
            },
          },
          {
            title: '必填',
            dataIndex: 'required',
            width: 70,
            render: (req: boolean, row) => (
              <Switch
                aria-label={`必填-${row.var}`}
                size="small"
                disabled={disabled || lockedSystemVars.has(row.var)}
                checked={req}
                onChange={checked => patchRow(row.var, { required: checked })}
              />
            ),
          },
          {
            title: '默认值',
            dataIndex: 'default_value',
            width: 130,
            render: (val: string, row) => (
              <Input
                aria-label={`默认值-${row.var}`}
                size="small"
                disabled={disabled || lockedSystemVars.has(row.var)}
                value={val}
                placeholder="可选"
                onChange={e => patchRow(row.var, { default_value: e.target.value })}
              />
            ),
          },
          {
            title: '空值展示',
            dataIndex: 'empty_display',
            width: 95,
            render: (val: string, row) => (
              <Input
                aria-label={`空值展示-${row.var}`}
                size="small"
                disabled={disabled}
                value={val}
                placeholder="如 /"
                onChange={e => patchRow(row.var, { empty_display: e.target.value })}
              />
            ),
          },
          {
            title: '格式规则',
            dataIndex: 'format',
            width: 140,
            render: (val: string, row) => (
              <Input
                aria-label={`格式-${row.var}`}
                size="small"
                disabled={disabled}
                value={val}
                placeholder="如 YYYY年MM月DD日"
                onChange={e => patchRow(row.var, { format: e.target.value })}
              />
            ),
          },
          ...(allowAddCustom && !disabled
            ? [
                {
                  title: '操作',
                  width: 70,
                  render: (_: unknown, row: TemplateFieldMappingItem) =>
                    !lockedSystemVars.has(row.var) && row.source === 'manual' ? (
                      <Button
                        type="link"
                        danger
                        size="small"
                        onClick={() => handleRemoveCustom(row.var)}
                      >
                        移除
                      </Button>
                    ) : (
                      '—'
                    ),
                },
              ]
            : []),
        ]}
      />
      {allowAddCustom && !disabled && (
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          <Input
            aria-label="新增自定义占位变量名"
            size="small"
            style={{ width: 220 }}
            value={newVarName}
            placeholder="声明自定义变量名（默认人工填）"
            onChange={e => setNewVarName(e.target.value)}
            onPressEnter={handleAddCustom}
          />
          <Button size="small" onClick={handleAddCustom}>
            添加人工填变量
          </Button>
        </div>
      )}
    </div>
  );
}
