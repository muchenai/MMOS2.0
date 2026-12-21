import { useCallback, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../../shared/api/client';
import { ResourceState } from '../../projects/ResourceState';
import { type Capabilities, result } from '../../projects/api';
import { usePayrollAction, usePayrollRead } from '../monthlyTrialRequests';
import ClosingNotice from './ClosingNotice';

type Action = 'collect' | 'calculate' | 'waive' | 'approval' | 'reopen';
const labels: Record<Action,string> = {collect:'同步补贴与培训数据',calculate:'执行算薪核对',waive:'登记免扣个税',approval:'关联飞书审批单',reopen:'关联飞书更正审批开启重算'};
const stateLabels: Record<string,string>={COLLECTING:'待核对',CALCULATED:'核对通过',LOCKED:'已归档'};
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
    if(k==='reopen')return data.state==='LOCKED'&&data.active_version!=null&&ops?.['payroll.reopen_monthly_salary']===true;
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
      if(mode==='reopen'&&status.active_version!=null)return result(erpApi.POST('/api/v1/payroll/closing/reopen',{body:{...base,version:status.active_version,approval_ref:v.approval!.trim(),reason:v.reason!.trim()}}));
      if(mode==='approval'&&status.calculation_id)return result(erpApi.POST('/api/v1/payroll/closing/approval-link',{body:{...base,approval_ref:v.approval!.trim(),reason:(v.reason??'').trim()}}));
      throw new Error('请先完成本月算薪核对，再关联飞书审批单');
    },()=>{setOp(undefined);query.reload();});
  }
  const versionTag=data.active_version?` · 当前生效版本 V${data.active_version}`:'';
  const approvalTag=data.linked_approval_ref?` · 飞书审批单 ${data.linked_approval_ref}`:'';
  return <Space orientation="vertical" style={{width:'100%'}}>
    <Alert showIcon type={data.state==='LOCKED'?'success':'info'} title={`${month} · ${stateLabels[data.state]??data.state} · 修改次数 ${data.revision}${versionTag}${approvalTag}`} description={data.digest?<Typography.Text copyable>核对码：{data.digest}</Typography.Text>:undefined} />
    <Space wrap>{(Object.keys(labels) as Action[]).filter(allowed).map(k=><Button key={k} type={k==='calculate'||k==='reopen'?'primary':'default'} disabled={(k!=='reopen'&&data.state==='LOCKED')||(k==='approval'&&!data.calculation_id)} onClick={()=>choose(k)}>{labels[k]}</Button>)}<Button onClick={query.reload}>刷新</Button></Space>
    <Table rowKey="id" size="small" pagination={false} dataSource={data.history} locale={{emptyText:'本月暂无版本记录'}} columns={[{title:'版本号',dataIndex:'version',render:v=>`V${v}`},{title:'状态',dataIndex:'mode',render:(mode,row)=>mode==='CALCULATED_SNAPSHOT'?(row.version===data.active_version?'生效中':'历史版本'):'已归档'},{title:'生成时间',dataIndex:'locked_at'},{title:'审批单号或版本编号',dataIndex:'approval_ref'},{title:'核对码',dataIndex:'digest',ellipsis:true}]} />
    {data.notices.map(n=><ClosingNotice key={n.id} notice={n} month={month} revision={data.revision} reload={query.reload} onDenied={denied}/>)}
    {!op&&action.error&&<Alert type="error" title={action.error.message}/>}
    {op&&<Modal open title={labels[op]} onCancel={()=>{if(!action.pending)setOp(undefined);}} okText="确认提交" confirmLoading={action.pending} onOk={()=>form.submit()}>
      <Typography.Paragraph>工资归属月 {month}，当前修改次数 {data.revision}。{op==='approval'?'审批中或驳回时可直接修改重算。':op==='reopen'?'须提供飞书已终审通过的薪资更正审批单号，开启后不影响历史归档快照，直至新版终审归档演进下一版本。':''}</Typography.Paragraph>
      <Form layout="vertical" form={form} onFinish={submit} onValuesChange={action.reset} disabled={action.pending}>
        {op==='approval'&&<><Form.Item name="approval" label="飞书审批单号" rules={[{required:true,whitespace:true}]}><Input maxLength={128} placeholder="请输入飞书薪资审批单号"/></Form.Item><Form.Item name="reason" label="版本备注（更正重算时选填）"><Input.TextArea maxLength={500}/></Form.Item></>}
        {op==='reopen'&&<><Form.Item name="approval" label="飞书更正审批单号" rules={[{required:true,whitespace:true}]}><Input maxLength={128} placeholder="请输入已终审通过的飞书更正审批单号"/></Form.Item><Form.Item name="reason" label="更正原因" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={500} placeholder="请说明本次更正重算的原因"/></Form.Item></>}
        {(op==='waive'||op==='collect')&&<Form.Item label="审批或依据编号" name="ref" rules={[{required:true,whitespace:true}]}><Input maxLength={128}/></Form.Item>}
        {op==='collect'&&<><Form.Item name="training" label="本月培训应发记录编号（多个用逗号分隔，无记录可留空）"><Input/></Form.Item><Form.Item name="attest" valuePropName="checked" rules={[{validator:(_,v)=>v?Promise.resolve():Promise.reject(new Error('须核对全月资料'))}]}><Checkbox>我已核对本月全部补贴与培训数据（含 0 元项）</Checkbox></Form.Item></>}
        {op==='waive'&&<><Form.Item name="person" label="人员编号" rules={[{required:true}]}><InputNumber min={1} precision={0}/></Form.Item><Form.Item name="active" valuePropName="checked"><Checkbox>设为免扣个税（不勾选则取消）</Checkbox></Form.Item><Form.Item name="reason" label="原因" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={500}/></Form.Item></>}
      </Form>{action.error&&<Alert type="error" showIcon title={action.error.message}/>}
    </Modal>}
  </Space>;
}
export default function ClosingPage({capabilities}:{capabilities:Capabilities}){
 const [m,setM]=useState(()=>dayjs().subtract(1,'month').format('YYYY-MM'));
 return <ScrollableListPage title="月薪核对与归档" filters={<DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${m}-01`)} onChange={v=>v&&setM(v.format('YYYY-MM'))}/>}><ClosingMonth key={`${m}:${JSON.stringify(capabilities.operations)}`} month={m} capabilities={capabilities}/></ScrollableListPage>;
}
