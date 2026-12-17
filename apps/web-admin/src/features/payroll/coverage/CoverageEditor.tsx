import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Form, Input, Modal, Select, Space, Typography } from 'antd';
import { createUuid } from '../../../shared/api/idempotencyKey';
import { ApiError } from '../../projects/api';
import { coverageApi, downloadChanges, type BillInput, type BillRow, type CoverageKind, type Desk, type PersonRow, type TaskRow } from './coverageApi';

export type EditTarget = {mode:'profile'|'request'; row:PersonRow} | {mode:'submit'|'evidence'|'receipt';row:TaskRow} | {mode:'confirm';row:BillRow} | {mode:'bill'|'export'} | {mode:'retry';row:Desk['notices'][number]};
const titles={profile:'维护公积金档案',request:'手动发起增减员',submit:'标记已提交办理',evidence:'上传办理回执',receipt:'录入回执结果',bill:'登记月度缴费／退费',confirm:'确认月度账单',export:'导出增减员名单',retry:'核实并重发通知'};
const required=[{required:true,message:'请填写此项'}];
type Data={city:string;account:string;base:string;personal_rate:string;employer_rate:string;note:string;action:'ADD'|'STOP'|'DEFER'|'BACKPAY';event_on:string;fee_month:string;reason:string;outcome:'SUCCESS'|'FAILED';evidence_id:number;effective_on:string;entity_id:number;declared_premium:string;declared_refund:string;lines:BillInput['rows'];round?:'EARLY_MONTH'|'MID_MONTH'|'MONTH';mode:'MANUAL'|'IMPORT'};
function text(name:string,label:string,type='text',mandatory=true){return <Form.Item key={name} name={name} label={label} rules={mandatory?required:undefined}><Input type={type} autoComplete="off"/></Form.Item>;}
export function CoverageEditor({target,kind,month,entities,close,done,denied}:{target:EditTarget;kind:CoverageKind;month:string;entities:Desk['entities'];close:()=>void;done:()=>void;denied:(e:Error)=>void}) {
  const [form]=Form.useForm<Data>();const [file,setFile]=useState<File>();const [error,setError]=useState('');const [busy,setBusy]=useState(false);const [key,setKey]=useState(createUuid);
  const active = useRef(true);
  useEffect(() => { active.current = true; return () => { active.current = false; }; }, []);
  const billMode=Form.useWatch('mode',form);const ok=Form.useWatch('outcome',form)!=='FAILED';
  const selectEntity=<Form.Item name="entity_id" label="公司主体" rules={required}><Select options={entities.map(e=>({value:e.id,label:e.name}))}/></Form.Item>;
  const chooseFile=(accept:string)=><Form.Item label="选择本地文件" required><input aria-label="选择本地文件" type="file" accept={accept} onChange={e=>{setFile(e.target.files?.[0]);setKey(createUuid());}}/></Form.Item>;
  async function save(){
    if(busy)return;let d:Data;try{d=await form.validateFields();}catch{return;}
    setBusy(true);setError('');try{
      switch(target.mode){
      case 'profile': await coverageApi.profile(key,{kind,profile_id:target.row.id,expected_version:target.row.version,city:d.city,account:d.account,base:d.base,personal_rate:d.personal_rate,employer_rate:d.employer_rate,...(d.note === (target.row.note ?? '') ? {} : {note:d.note ?? ''})});break;
      case 'request': await coverageApi.request(key,{kind,profile_id:target.row.id,expected_version:target.row.version,action:d.action,event_on:d.event_on,fee_month:d.fee_month,reason:d.reason});break;
      case 'submit': await coverageApi.submit(key,{kind,task_id:target.row.id,expected_version:target.row.version});break;
      case 'evidence': if(!file)throw new Error('请先选择办理回执。');await coverageApi.evidence(key,{kind,task_id:target.row.id,expected_version:target.row.version},file);break;
      case 'receipt': await coverageApi.receipt(key,{kind,task_id:target.row.id,expected_version:target.row.version,evidence_id:d.evidence_id,success:ok,effective_on:ok?d.effective_on:null,fee_month:ok?d.fee_month:null});break;
      case 'confirm': await coverageApi.billConfirm(key,{kind:'LIABILITY',bill_id:target.row.id,expected_version:target.row.version});break;
      case 'bill': {const input={kind:'LIABILITY' as const,entity_id:d.entity_id,month,declared_premium:d.declared_premium,declared_refund:d.declared_refund};if(d.mode==='IMPORT'){if(!file)throw new Error('请选择账单文件。');await coverageApi.billImport(key,input,file);}else await coverageApi.billStage(key,{...input,rows:d.lines});break;}
      case 'export': {const r=await coverageApi.export(key,{kind,month,entity_id:d.entity_id,round:d.round??null});if(active.current) downloadChanges(kind,month,r.content);break;}
      case 'retry': await coverageApi.retry(key,{kind,notice_id:target.row.id,expected_attempts:target.row.attempts,verified_not_delivered:true});break;
      }
      if (active.current) done();
    }catch(e){if(!active.current)return;if(e instanceof ApiError && [401,403].includes(e.status)){denied(e);close();}else setError(e instanceof Error?e.message:'请求失败，请重试');}finally{if(active.current)setBusy(false);}
  }
  const initial={fee_month:month,outcome:'SUCCESS',mode:'MANUAL',entity_id:entities.length===1?entities[0].id:undefined,lines:[{employee_no:'',premium:'',refund:'0.00'}],...(target.mode==='profile'?{city:target.row.city,base:target.row.base,personal_rate:target.row.personal_rate,employer_rate:target.row.employer_rate,note:target.row.note??''}:{})};
  return <Modal open title={titles[target.mode]} onCancel={()=>!busy&&close()} onOk={()=>void save()} confirmLoading={busy} okText={target.mode==='retry'?'已核实未送达，重发':'确认'}>
    {error&&<Alert showIcon type="error" title={error}/>}
    <Form form={form} layout="vertical" initialValues={initial} onValuesChange={()=>setKey(createUuid())}>
      {target.mode==='profile'&&<>{text('city','缴存城市')}{text('account','完整缴存账号（加密保存）')}{text('base','缴存基数（元）')}{text('personal_rate','个人比例（%）')}{text('employer_rate','单位比例（%）')}{text('note','异地／代缴说明','text',false)}</>}
      {target.mode==='request'&&<><Form.Item name="action" label="办理类别" rules={required}><Select options={(kind==='FUND'?['ADD','STOP','DEFER','BACKPAY']:['STOP']).map(v=>({value:v,label:({ADD:'增员',STOP:'封存／退保',DEFER:'暂缓待补缴',BACKPAY:'单月补缴'})[v]}))}/></Form.Item>{text('event_on','变动日期','date')}{text('fee_month','费款月','month')}{text('reason','已核实的办理依据')}</>}
      {target.mode==='submit'&&<Typography.Paragraph>请在对外提交后登记。登记不会改变当前参保状态。</Typography.Paragraph>}
      {target.mode==='evidence'&&<>{chooseFile('.pdf,.png,.jpeg,.jpg')}<Typography.Text type="secondary">文件不超过 2MB。上传归档完成后，刷新列表即可录入结果。</Typography.Text></>}
      {target.mode==='receipt'&&<><Form.Item name="evidence_id" label="本次办理回执" rules={required}><Select options={target.row.receipts.filter(r=>r.archive==='READY'&&!r.outcome&&r.version===target.row.version).map(r=>({value:r.id,label:`#${r.id} · ${r.fingerprint.slice(0,12)}`}))}/></Form.Item><Form.Item name="outcome" label="回执结果"><Select options={[{value:'SUCCESS',label:'办理成功'},{value:'FAILED',label:'办理失败，不改在保状态'}]}/></Form.Item>{ok&&<>{text('effective_on','办理实际生效日','date')}{text('fee_month','回执费款月','month')}</>}</>}
      {target.mode==='confirm'&&<Typography.Paragraph>请先逐人核对明细。确认后，账单将计入该公司当月费用，不能再修改。</Typography.Paragraph>}
      {target.mode==='bill'&&<>{selectEntity}{text('declared_premium','账单缴费合计（元）')}{text('declared_refund','账单退费合计（元）')}<Form.Item name="mode" label="账单来源"><Select options={[{value:'MANUAL',label:'按工号手工登记'},{value:'IMPORT',label:'导入标准账单文件'}]}/></Form.Item>{billMode==='IMPORT'?chooseFile('.xlsx,.csv'):<Form.List name="lines">{(fields,{add,remove})=><>{fields.map(f=><Space key={f.key} align="start"><Form.Item name={[f.name,'employee_no']} label="工号" rules={required}><Input/></Form.Item><Form.Item name={[f.name,'premium']} label="缴费" rules={required}><Input/></Form.Item><Form.Item name={[f.name,'refund']} label="退费" rules={required}><Input/></Form.Item><Button disabled={fields.length===1} onClick={()=>remove(f.name)}>移除</Button></Space>)}<Button onClick={()=>add({refund:'0.00'})}>添加人员</Button></>}</Form.List>}</>}
      {target.mode==='export'&&<>{selectEntity}{kind==='FUND'&&<Form.Item name="round" label="办理轮次"><Select allowClear placeholder="全部轮次" options={[{value:'MID_MONTH',label:'当月 15–20 日轮'},{value:'EARLY_MONTH',label:'月初轮'}]}/></Form.Item>}<Typography.Text type="secondary">按标准模板导出，并记录操作人、公司、月份和文件校验码。</Typography.Text></>}
      {target.mode==='retry'&&<Alert type="warning" showIcon title="请先在飞书确认未收到原通知，避免重复发送。"/>}
    </Form>
  </Modal>;
}
