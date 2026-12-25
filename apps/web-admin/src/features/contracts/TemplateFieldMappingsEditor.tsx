import { useState } from 'react';
import { Button, Empty, Input, Select, Switch, Table, Tag, Typography } from 'antd';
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
    { value: 'system', label: '系统自动读取' },
    { value: 'computed', label: '系统自动计算' },
    ...(allowApplicationSource ? [{ value: 'application', label: '证明申请单' }] : []),
    { value: 'manual', label: '发送前手填' },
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
        若 Word 模板中新增了系统未内置的 {'{{字段}}'}，可在此添加并设置是否必填与默认值；姓名、身份证、公司等核心字段由系统自动读取，不可修改。
      </Typography.Text>
      <Table<TemplateFieldMappingItem>
        rowKey="var"
        size="small"
        pagination={false}
        scroll={{ x: 'max-content' }}
        dataSource={value}
        locale={{
          emptyText: (
            <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无自定义字段" />
          ),
        }}
        tableLayout="fixed"
        columns={[
          {
            title: '字段名称',
            dataIndex: 'var',
            width: 150,
            fixed: 'left',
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
            title: '为空时显示',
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
                  fixed: 'right' as const,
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
        <div style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap' }}>
          <Input
            aria-label="新增自定义字段名"
            size="small"
            style={{ width: 320, maxWidth: '100%' }}
            value={newVarName}
            placeholder="输入自定义字段名，如：餐补标准"
            onChange={e => setNewVarName(e.target.value)}
            onPressEnter={handleAddCustom}
          />
          <Button size="small" onClick={handleAddCustom}>
            添加自定义字段
          </Button>
        </div>
      )}
    </div>
  );
}
