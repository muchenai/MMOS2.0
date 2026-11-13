import { expect, test, type Page } from "@playwright/test";
const access = Object.fromEntries("business_date payer summary income expense is_opening remarks status purpose evidence_reference transaction_reference reference_scope original_entry_id balance balance_before recorded_actor inclusion_state allocated_amount unallocated_amount allocation_status created_at updated_at".split(" ").map(key => [key,{read:"full",editable:false,exportable:true}]));
const entry = {id:1,version:1,source_kind:"MANUAL",business_date:"2026-11-12",summary:"检查流水",payer:"测试客户",income:"100",expense:"0",status:"ACTIVE",is_opening:false,purpose:"BUSINESS",inclusion_state:"POSTED",recorded_actor:1,recorded_actor_name:"操作人甲",allocations:[],history:[],field_access:access};
async function cash(page: Page) {
 await page.route("**/api/**", async(route)=> {const path=new URL(route.request().url()).pathname;if(!path.startsWith("/api/"))return route.continue(); return route.fulfill({json:path.endsWith("/cash-journal")?{items:[entry],total:1}:entry});});
 await page.goto("/test/browser/bug-audit.html?mode=cash");
 await expect(page.getByRole("button",{name:"查看明细",exact:true})).toBeVisible();
}
test("BAL-001 authorized actor is visible",async({page})=>{
 await cash(page);await page.getByRole("button",{name:"查看明细",exact:true}).click();
 const row=page.getByRole("dialog").locator("tr").filter({has:page.getByText("操作人",{exact:true})});
 await expect(row).toContainText("操作人甲");
 console.log("BAL-001: recorded_actor full + recorded_actor_name returned; detail displays 操作人甲");
});
test("UI-001 restores focus after escape",async({page})=>{
 await cash(page);const trigger=page.getByRole("button",{name:"查看明细",exact:true});await trigger.focus();await page.keyboard.press("Enter");await expect(page.getByRole("dialog")).toBeVisible();await page.keyboard.press("Escape");await expect(page.getByRole("dialog")).toHaveCount(0);
 await page.waitForTimeout(10000);expect(await trigger.evaluate(el=>document.activeElement===el)).toBe(true);console.log("UI-001 active element:",await page.evaluate(()=>document.activeElement?.tagName));
});
test("DIAG-001 retains searched project selection",async({page})=>{
 await page.route("**/api/**",async route=>{const path=new URL(route.request().url()).pathname;if(!path.startsWith("/api/"))return route.continue();return route.fulfill({json:path.endsWith("/people-options")?[{id:1,name:"测试人员",status:"ACTIVE"}]:{count:1,items:[{id:12,label:"项目甲"}]}});});
 await page.goto("/test/browser/bug-audit.html?mode=diag");
 await page.getByRole("combobox",{name:"诊断人员"}).click();await page.locator(".ant-select-dropdown:visible").getByText("测试人员",{exact:true}).click();
 await page.getByRole("combobox",{name:"诊断方向"}).click();await page.locator(".ant-select-dropdown:visible").getByText("项目成本查看",{exact:true}).click();
 const select=page.getByRole("combobox",{name:"诊断单据"});await select.fill("项目甲");await page.locator(".ant-select-dropdown:visible").getByText("项目甲",{exact:true}).click();
 await expect(page.getByRole("button",{name:"开始诊断"})).toBeEnabled();console.log("DIAG-001: searched project selected and diagnosis enabled");
});
test("UPD-001 denied recruitment leaves trial confirmation usable",async({page})=>{
 let reads=0,denials=0;
 await page.route("**/api/**",async route=>{const path=new URL(route.request().url()).pathname;if(!path.startsWith("/api/"))return route.continue();
 if(path.endsWith("/options")){denials++;await new Promise(r=>setTimeout(r,600));return route.fulfill({status:403,json:{detail:"没有招聘权限"}});}
 reads++;return route.fulfill({json:{trial_id:8,project_id:12,status:"IN_PROGRESS",project_status:"TRIAL",version:1,can_record_result:true,can_record_failure:true,can_complete_retrospective:false,revisions:[],result:"",flow_revision:7,output_binding_required:false}});
 });
 await page.goto("/test/browser/bug-audit.html?mode=trial");await page.getByRole("button",{name:"试标通过",exact:true}).click();await expect(page.getByText("确认试标通过？",{exact:true})).toBeVisible();
 await page.waitForTimeout(2500);expect(reads).toBe(1);expect(denials).toBe(1);await expect(page.getByText("确认试标通过？",{exact:true})).toBeVisible();
 console.log(`UPD-001: trial reads=${reads}, denied recruitment reads=${denials}`);
});
