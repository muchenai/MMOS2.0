import { useCallback, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../../shared/api/client';
import { ResourceState } from '../../projects/ResourceState';
import { type Capabilities, result } from '../../projects/api';
import { usePayrollAction, usePayrollRead } from '../monthlyTrialRequests';
import ClosingNotice from './ClosingNotice';

type Action = 'collect' | 'calculate' | 'waive' | 'approval';
const labels: Record<Action,string> = {collect:'采集一期补贴与培训',calculate:'试算核对',waive:'登记个税豁免',approval:'关联飞书审批单'};
const stateLabels: Record<string,string>={COLLECTING:'采集预检',CALCULATED:'试算核对',LOCKED:'已归档'};
type Fields={approval?:string;reason?:string;ref?:string;person?:number;active?:boolean;training?:string;attest?:boolean};

function ClosingMonth({month,capabilities}:{month:string;capabilities:Capabilities}) {
  const [denial,setDenial]=useState<Error>();const [op,setOp]=useState<Action>();const [form]=Form.useForm<Fields>();
  const denied=useCallback((e:Error)=>{setDenial(e);setOp(undefined);},[]);
  const query=usePayrollRead(useCallback((signal:AbortSignal)=>result(erpApi.GET('/api/v1/payroll/closing/status',{params:{query:{month}},signal,cache:'no-store'})),[month]),denied);
  const action=usePayrollAction(denied);const data=query.data;
  if(denial||query.error||!data)return <ResourceState error={denial||query.error} reload={()=>{setDenial(undefined);query.reload();}}/>;
  const ops=capabilities.operations;
  const allowed=(k:Action)=>{
    if(k==='collect')return ops?.['payroll.prepare_monthly_salary']===true&&ops?.['payroll.view_subsidy_ledgers']===true;
    if(k==='calculate')return ops?.['payroll.prepare_monthly_salary']===true;
    if(k==='waive')return ops?.['payroll.waive_monthly_income_tax']===true;
    return ops?.['payroll.prepare_monthly_salary']===true||ops?.['payroll.lock_monthly_salary']===true;
  };
  function choose(k:Action){action.reset();form.resetFields();if(k==='approval'&&data?.linked_approval_ref)form.setFieldsValue({approval:data.linked_approval_ref});setOp(k);}
  function submit(v:Fields){if(!op||!data||!allowed(op))return;const mode=op; const status=data;
    const ids=(v.training??'').trim().split(/[\s,，]+/).filter(Boolean);
    if(mode==='collect' && (ids.some(id=>!/^\d+$/.test(id)||!Number.isSafeInteger(Number(id))||Number(id)<=0)||new Set(ids).size!==ids.length)){form.setFields([{name:'training',errors:['请输入不重复的应发记录编号']}]);return;}
    void action.run(async idempotency_key=>{const base={month,expected_revision:status.revision,idempotency_key};
      if(mode==='collect')return result(erpApi.POST('/api/v1/payroll/closing/collect',{body:{...base,source_ref:v.ref!.trim(),training_payable_ids:ids.map(Number),attest_complete:true}}));
      if(mode==='calculate')return result(erpApi.POST('/api/v1/payroll/closing/calculate',{body:base}));
      if(mode==='waive')return result(erpApi.POST('/api/v1/payroll/closing/tax-waiver',{body:{...base,person_id:v.person!,reason:v.reason!.trim(),authority_ref:v.ref!.trim(),active:v.active===true}}));
      if(mode==='approval'&&status.calculation_id)return result(erpApi.POST('/api/v1/payroll/closing/approval-link',{body:{...base,approval_ref:v.approval!.trim(),reason:(v.reason??'').trim()}}));
      throw new Error('请先完成本月试算核对，再关联飞书审批单');
    },()=>{setOp(undefined);query.reload();});
  }
  const versionTag=data.active_version?` · 当前生效快照 V${data.active_version}`:'';
  const approvalTag=data.linked_approval_ref?` · 飞书审批单 ${data.linked_approval_ref}`:'';
  return <Space orientation="vertical" style={{width:'100%'}}>
    <Alert showIcon type={data.state==='LOCKED'?'success':'info'} title={`${month} · ${stateLabels[data.state]??data.state} · 修订 ${data.revision}${versionTag}${approvalTag}`} description={data.digest?<Typography.Text copyable>试算指纹：{data.digest}</Typography.Text>:'试算核对通过后即可直接出具正式发薪底表、报税底表与员工工资条；关联飞书审批单后终审通过自动归档，如有调整直接重算生成下一版本快照。'} />
    <Space wrap>{(Object.keys(labels) as Action[]).filter(allowed).map(k=><Button key={k} type={k==='calculate'?'primary':'default'} disabled={data.state==='LOCKED'||(k==='approval'&&!data.calculation_id)} onClick={()=>choose(k)}>{labels[k]}</Button>)}<Button onClick={query.reload}>刷新状态</Button></Space>
    <Table rowKey="id" size="small" pagination={false} dataSource={data.history} locale={{emptyText:'本月尚无快照归档版本'}} columns={[{title:'快照版本',dataIndex:'version',render:v=>`V${v}`},{title:'版本状态',dataIndex:'mode',render:m=>m==='CALCULATED_SNAPSHOT'?'试算快照':'已归档'},{title:'生成时间',dataIndex:'locked_at'},{title:'审批/快照编号',dataIndex:'approval_ref'},{title:'试算指纹',dataIndex:'digest',ellipsis:true}]} />
    {data.notices.map(n=><ClosingNotice key={n.id} notice={n} month={month} revision={data.revision} reload={query.reload} onDenied={denied}/>)}
    {!op&&action.error&&<Alert type="error" title={action.error.message}/>}
    {op&&<Modal open title={labels[op]} onCancel={()=>{if(!action.pending)setOp(undefined);}} okText="确认办理" confirmLoading={action.pending} onOk={()=>form.submit()}>
      <Typography.Paragraph>工资归属月 {month}，当前修订 {data.revision}。{op==='approval'?'关联飞书终审单号后，终审通过将自动归档并执行四项联动；未终审或驳回时可直接修改重算。':''}</Typography.Paragraph>
      <Form layout="vertical" form={form} onFinish={submit} onValuesChange={action.reset} disabled={action.pending}>
        {op==='approval'&&<><Form.Item name="approval" label="飞书审批单号" rules={[{required:true,whitespace:true}]}><Input maxLength={128} placeholder="请输入飞书薪资审批实例编号"/></Form.Item><Form.Item name="reason" label="版本备注（更正重算时选填）"><Input.TextArea maxLength={500}/></Form.Item></>}
        {(op==='waive'||op==='collect')&&<Form.Item label="核准依据编号" name="ref" rules={[{required:true,whitespace:true}]}><Input maxLength={128}/></Form.Item>}
        {op==='collect'&&<><Form.Item name="training" label="本月培训应发记录编号（逗号分隔；确无记录可留空）"><Input/></Form.Item><Form.Item name="attest" valuePropName="checked" rules={[{validator:(_,v)=>v?Promise.resolve():Promise.reject(new Error('须核对全月资料'))}]}><Checkbox>我已核对月度台账及零发生项目</Checkbox></Form.Item></>}
        {op==='waive'&&<><Form.Item name="person" label="人员统一 ID" rules={[{required:true}]}><InputNumber min={1} precision={0}/></Form.Item><Form.Item name="active" valuePropName="checked"><Checkbox>确认豁免（不勾选为撤销）</Checkbox></Form.Item><Form.Item name="reason" label="原因" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={500}/></Form.Item></>}
      </Form>{action.error&&<Alert type="error" showIcon title={action.error.message}/>}
    </Modal>}
  </Space>;
}
export default function ClosingPage({capabilities}:{capabilities:Capabilities}){
 const [m,setM]=useState(()=>dayjs().subtract(1,'month').format('YYYY-MM'));
 return <ScrollableListPage title="算薪校验与归档" filters={<DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${m}-01`)} onChange={v=>v&&setM(v.format('YYYY-MM'))}/>}><ClosingMonth key={`${m}:${JSON.stringify(capabilities.operations)}`} month={m} capabilities={capabilities}/></ScrollableListPage>;
}
