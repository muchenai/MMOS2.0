import { useCallback, useState } from 'react';
import { ScrollableListPage } from '@mmos/ui';
import { Alert, Button, Checkbox, DatePicker, Form, Input, InputNumber, Modal, Space, Table, Typography } from 'antd';
import dayjs from 'dayjs';
import { erpApi } from '../../../shared/api/client';
import { ResourceState } from '../../projects/ResourceState';
import { type Capabilities, result } from '../../projects/api';
import { usePayrollAction, usePayrollRead } from '../monthlyTrialRequests';
import ClosingNotice from './ClosingNotice';

type Action = 'collect' | 'calculate' | 'waive' | 'lock' | 'reopen';
const labels: Record<Action,string> = {collect:'采集一期补贴与培训',calculate:'固化试算',waive:'登记个税豁免',lock:'核验飞书终审并锁账',reopen:'反锁并建立更正版'};
const perms: Record<Action,string>={collect:'prepare_monthly_salary',calculate:'prepare_monthly_salary',waive:'waive_monthly_income_tax',lock:'lock_monthly_salary',reopen:'reopen_monthly_salary'};
const stateLabels: Record<string,string>={COLLECTING:'采集预检',CALCULATED:'试算核对',LOCKED:'锁定归档'};
type Fields={approval?:string;reason?:string;ref?:string;person?:number;active?:boolean;training?:string;attest?:boolean};

function ClosingMonth({month,capabilities}:{month:string;capabilities:Capabilities}) {
  const [denial,setDenial]=useState<Error>();const [op,setOp]=useState<Action>();const [form]=Form.useForm<Fields>();
  const denied=useCallback((e:Error)=>{setDenial(e);setOp(undefined);},[]);
  const query=usePayrollRead(useCallback((signal:AbortSignal)=>result(erpApi.GET('/api/v1/payroll/closing/status',{params:{query:{month}},signal,cache:'no-store'})),[month]),denied);
  const action=usePayrollAction(denied);const data=query.data;
  if(denial||query.error||!data)return <ResourceState error={denial||query.error} reload={()=>{setDenial(undefined);query.reload();}}/>;
  const last=data.history[0];const allowed=(k:Action)=>capabilities.operations?.[`payroll.${perms[k]}`]===true && (k!=='collect'||capabilities.operations?.['payroll.view_subsidy_ledgers']===true);
  function choose(k:Action){action.reset();form.resetFields();setOp(k);}
  function submit(v:Fields){if(!op||!data||!allowed(op))return;const mode=op; const status=data;
    const ids=(v.training??'').trim().split(/[\s,，]+/).filter(Boolean);
    if(mode==='collect' && (ids.some(id=>!/^\d+$/.test(id)||!Number.isSafeInteger(Number(id))||Number(id)<=0)||new Set(ids).size!==ids.length)){form.setFields([{name:'training',errors:['请输入不重复的应发记录编号']}]);return;}
    void action.run(async idempotency_key=>{const base={month,expected_revision:status.revision,idempotency_key};
      if(mode==='collect')return result(erpApi.POST('/api/v1/payroll/closing/collect',{body:{...base,source_ref:v.ref!.trim(),training_payable_ids:ids.map(Number),attest_complete:true}}));
      if(mode==='calculate')return result(erpApi.POST('/api/v1/payroll/closing/calculate',{body:base}));
      if(mode==='waive')return result(erpApi.POST('/api/v1/payroll/closing/tax-waiver',{body:{...base,person_id:v.person!,reason:v.reason!.trim(),authority_ref:v.ref!.trim(),active:v.active===true}}));
      if(mode==='lock'&&status.calculation_id&&status.digest)return result(erpApi.POST('/api/v1/payroll/closing/lock',{body:{...base,calculation_id:status.calculation_id,digest:status.digest,approval_ref:v.approval!.trim()}}));
      if(mode==='reopen'&&last)return result(erpApi.POST('/api/v1/payroll/closing/reopen',{body:{...base,version:last.version,reason:v.reason!.trim(),approval_ref:v.approval!.trim()}}));
      throw new Error('没有当前可办理的版本，请刷新');
    },()=>{setOp(undefined);query.reload();});
  }
  return <Space orientation="vertical" style={{width:'100%'}}>
    <Alert showIcon type={data.state==='LOCKED'?'success':'info'} title={`${month} · ${stateLabels[data.state]??data.state} · 修订 ${data.revision}`} description={data.digest?<Typography.Text copyable>送审指纹：{data.digest}</Typography.Text>:'锁账以当前试算指纹和飞书终审为依据。没有核准配置时只显示阻断，不会发薪。'} />
    <Space wrap>{(Object.keys(labels) as Action[]).filter(allowed).map(k=><Button key={k} danger={k==='reopen'} type={k==='lock'?'primary':'default'} disabled={k==='reopen'?data.state!=='LOCKED':data.state==='LOCKED'||(k==='lock'&&!data.calculation_id)} onClick={()=>choose(k)}>{labels[k]}</Button>)}<Button onClick={query.reload}>刷新归档</Button></Space>
    <Table rowKey="id" size="small" pagination={false} dataSource={data.history} locale={{emptyText:'本月尚无锁账版本'}} columns={[{title:'只读版本',dataIndex:'version',render:v=>`V${v}`},{title:'锁账时间',dataIndex:'locked_at'},{title:'终审实例',dataIndex:'approval_ref'},{title:'试算指纹',dataIndex:'digest',ellipsis:true}]} />
    {data.notices.map(n=><ClosingNotice key={n.id} notice={n} month={month} revision={data.revision} reload={query.reload} onDenied={denied}/>)}
    {!op&&action.error&&<Alert type="error" title={action.error.message}/>}
    {op&&<Modal open title={labels[op]} onCancel={()=>{if(!action.pending)setOp(undefined);}} okText="确认办理" confirmLoading={action.pending} onOk={()=>form.submit()}>
      <Typography.Paragraph>工资归属月 {month}，当前修订 {data.revision}。{op==='lock'?'确认后冻结发薪卡、培训、成本和工资条资格。':op==='reopen'?'保留历史，不删除已送达文件；更正后须重新送审。':''}</Typography.Paragraph>
      <Form layout="vertical" form={form} onFinish={submit} onValuesChange={action.reset} disabled={action.pending}>
        {(op==='lock'||op==='reopen')&&<Form.Item name="approval" label={op==='lock'?'飞书终审实例编号':'飞书更正审批实例编号'} rules={[{required:true,whitespace:true}]}><Input maxLength={128}/></Form.Item>}
        {(op==='waive'||op==='collect')&&<Form.Item label="核准依据编号" name="ref" rules={[{required:true,whitespace:true}]}><Input maxLength={128}/></Form.Item>}
        {op==='collect'&&<><Form.Item name="training" label="本月培训应发记录编号（逗号分隔；确无记录可留空）"><Input/></Form.Item><Form.Item name="attest" valuePropName="checked" rules={[{validator:(_,v)=>v?Promise.resolve():Promise.reject(new Error('须核对全月资料'))}]}><Checkbox>我已核对月度台账及零发生项目</Checkbox></Form.Item></>}
        {op==='waive'&&<><Form.Item name="person" label="人员统一 ID" rules={[{required:true}]}><InputNumber min={1} precision={0}/></Form.Item><Form.Item name="active" valuePropName="checked"><Checkbox>确认豁免（不勾选为撤销）</Checkbox></Form.Item></>}
        {(op==='waive'||op==='reopen')&&<Form.Item name="reason" label="原因" rules={[{required:true,whitespace:true}]}><Input.TextArea maxLength={500}/></Form.Item>}
      </Form>{action.error&&<Alert type="error" showIcon title={action.error.message}/>}
    </Modal>}
  </Space>;
}
export default function ClosingPage({capabilities}:{capabilities:Capabilities}){
 const [m,setM]=useState(()=>dayjs().subtract(1,'month').format('YYYY-MM'));
 return <ScrollableListPage title="月薪归档" filters={<DatePicker aria-label="工资归属月" picker="month" allowClear={false} value={dayjs(`${m}-01`)} onChange={v=>v&&setM(v.format('YYYY-MM'))}/>}><ClosingMonth key={`${m}:${JSON.stringify(capabilities.operations)}`} month={m} capabilities={capabilities}/></ScrollableListPage>;
}
