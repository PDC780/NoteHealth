// Run from NoteHealth/: node tests/browser_valuation.cjs (npm install playwright).
// NH_PYTHON selects Python; NH_BROWSER_CHANNEL=msedge uses installed Edge.
const {chromium}=require('playwright');
const {spawn}=require('node:child_process');
const assert=require('node:assert/strict');
const server=spawn(process.env.NH_PYTHON||'python',['-m','uvicorn','app:app','--host','127.0.0.1','--port','18080'],{stdio:'inherit'});
(async()=>{
 let browser;
 try{
  browser=await chromium.launch({channel:process.env.NH_BROWSER_CHANNEL||undefined});
  const page=await browser.newPage();const errors=[];
  page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(15000);
  let ready=false;
  for(let i=0;i<200;i++){
   try{await page.goto('http://127.0.0.1:18080/valuation');ready=true;break}
   catch{await new Promise(r=>setTimeout(r,200))}
  }
  assert(ready,'Server did not start');
  for(const [id,value] of Object.entries({model:'Synthetic Test',cpu:'Test CPU',gpu:'Test GPU',city:'Test City'}))await page.fill('#'+id,value);
  await page.check('#confirmed');await page.click('#calculate');
  await page.waitForFunction(()=>document.querySelector('#price').textContent.includes('Недостаточно данных'));
  const date=new Date().toISOString().slice(0,10);
  const csv='model,cpu,ram_gb,storage_gb,storage_type,gpu,city,price,url,observed_at,source,condition,verified\n'+
   `Synthetic Test,Test CPU,8,256,SSD,Test GPU,Test City,20000,https://example.org/synthetic,${date},authorized_import,working_good,true\n`;
  await page.setInputFiles('#csv',{name:'synthetic.csv',mimeType:'text/csv',buffer:Buffer.from(csv)});
  await page.click('#import');await page.waitForFunction(()=>document.querySelector('#marketMessage').textContent==='Аналогов: 1');
  assert(await page.locator('#output').isHidden());
  await page.selectOption('#cosmetic','moderate');await page.fill('#battery_wear','20');await page.selectOption('#smart_risk','ok');
  await page.click('#calculate');await page.waitForFunction(()=>document.querySelector('#message').textContent.startsWith('Отчёт готов'));
  assert((await page.textContent('#advertisement')).includes('16,490'));
  const download=page.waitForEvent('download');await page.click('#json');
  assert.equal((await download).suggestedFilename(),'notehealth-report.json');
  await page.fill('#defects','Скол');assert(await page.locator('#output').isHidden());
  await page.click('#clear');await page.click('#calculate');
  await page.waitForFunction(()=>document.querySelector('#price').textContent.includes('Недостаточно данных'));
  await page.setViewportSize({width:390,height:844});
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Mobile horizontal overflow');
  await page.goto('http://127.0.0.1:18080/inventory');
  const telemetry={smart_status:{passed:true},nvme_smart_health_information_log:{media_errors:3,percentage_used:101}};
  await page.setInputFiles('#smartFile',{name:'synthetic.json',mimeType:'application/json',buffer:Buffer.from(JSON.stringify(telemetry))});
  await page.click('#importSmart');
  await page.waitForFunction(()=>document.querySelector('#results').hidden===false);
  assert((await page.textContent('#origin')).includes('импортированный'));
  assert((await page.textContent('#summary')).includes('Есть признаки риска'));
  assert((await page.textContent('#summary')).includes('101%'));
  const xml='<BatteryReport><Battery><DesignCapacity>50000</DesignCapacity><FullChargeCapacity>30000</FullChargeCapacity></Battery></BatteryReport>';
  await page.setInputFiles('#batteryFile',{name:'synthetic.xml',mimeType:'application/xml',buffer:Buffer.from(xml)});
  await page.click('#importBattery');
  await page.waitForFunction(()=>document.querySelector('#summary').textContent.includes('40%'));
  assert((await page.textContent('#summary')).includes('SMART не получен'));
  const inventoryDownload=page.waitForEvent('download');await page.click('#save');
  assert.equal((await inventoryDownload).suggestedFilename(),'notehealth-inventory.json');
  const linked=await browser.newPage();linked.on('pageerror',e=>errors.push(e.message));
  await linked.goto('http://127.0.0.1:18080'+await page.getAttribute('#useEvidence','href'));
  await linked.waitForFunction(()=>document.querySelector('#evidenceStatus').textContent.startsWith('Приложен импортированный'));
  assert.equal(await linked.inputValue('#battery_wear'),'40');
  for(const [id,value] of Object.entries({model:'Synthetic Test',cpu:'Test CPU',gpu:'Test GPU',city:'Test City'}))await linked.fill('#'+id,value);
  await linked.fill('#battery_wear','0');await linked.check('#confirmed');await linked.click('#calculate');
  await linked.waitForFunction(()=>document.querySelector('#message').textContent.includes('Укажите причину'));
  await linked.fill('#overrideReason','Батарея заменена после отчёта, нужна повторная диагностика');
  const attachedResponse=linked.waitForResponse(r=>r.url().endsWith('/valuation/report'));
  await linked.click('#calculate');
  const attached=(await (await attachedResponse).json()).report;
  assert.equal(attached.diagnostics.batteries[0].wear_percent,40);
  assert.equal(attached.confirmed_condition.battery_wear,0);
  await linked.waitForFunction(()=>document.querySelector('#message').textContent.startsWith('Отчёт готов'));
  assert((await linked.textContent('#advertisement')).includes('Отличия от диагностики'));
  await linked.click('#detachEvidence');await linked.check('#confirmed');
  const manualResponse=linked.waitForResponse(r=>r.url().endsWith('/valuation/report'));
  await linked.click('#calculate');assert.deepEqual((await (await manualResponse).json()).report.diagnostics,{});
  await linked.close();
  await page.setInputFiles('#smartFile',{name:'bad.json',mimeType:'application/json',buffer:Buffer.from('{}')});
  await page.click('#importSmart');
  await page.waitForFunction(()=>document.querySelector('#status').textContent.includes('Нужен JSON'));
  assert(await page.locator('#results').isHidden(),'An invalid import must hide previous results');
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Inventory mobile overflow');
  await page.goto('http://127.0.0.1:18080/market');
  await page.locator('#candidates button').first().waitFor();
  await page.locator('#candidates button').first().click();
  assert.equal(await page.inputValue('#observed_at'),'','Catalog collection date must not become verification date');
  assert.equal(await page.isChecked('#reviewed'),false);
  await page.click('#new');
  const manual={model:'Synthetic Test',cpu:'Test CPU',gpu:'Test GPU',city:'Test City',ram_gb:'8',storage_gb:'256',price:'20000',url:'https://example.org/synthetic',observed_at:date};
  for(const [id,value] of Object.entries(manual))await page.fill('#'+id,value);
  await page.selectOption('#storage_type','SSD');await page.selectOption('#source','authorized_import');
  await page.click('#add');assert((await page.textContent('#message')).includes('Подтвердите'));
  await page.check('#reviewed');await page.click('#add');
  await page.waitForFunction(()=>document.querySelector('#exportStatus').textContent==='Подготовлено аналогов: 1');
  const csvDownload=page.waitForEvent('download');await page.click('#export');
  const exported=await csvDownload;assert.equal(exported.suggestedFilename(),'notehealth-verified-comparables.csv');
  const chunks=[];for await(const chunk of await exported.createReadStream())chunks.push(chunk);
  const reviewedCsv=Buffer.concat(chunks);
  assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),'Market mobile overflow');
  await page.goto('http://127.0.0.1:18080/valuation');
  for(const id of ['model','cpu','gpu','city'])await page.fill('#'+id,manual[id]);
  await page.setInputFiles('#csv',{name:'reviewed.csv',mimeType:'text/csv',buffer:reviewedCsv});await page.click('#import');
  await page.waitForFunction(()=>document.querySelector('#marketMessage').textContent==='Аналогов: 1');
  await page.fill('#battery_wear','0');await page.selectOption('#smart_risk','ok');await page.selectOption('#cosmetic','good');
  await page.check('#confirmed');await page.click('#calculate');
  await page.waitForFunction(()=>document.querySelector('#message').textContent.startsWith('Отчёт готов'));
  assert((await page.textContent('#advertisement')).includes('20,000'));
  assert.deepEqual(errors,[]);
  console.log('Browser flows passed: market review/export/import/price, diagnostic evidence, downloads, invalidation, mobile layout.');
 }finally{await browser?.close();server.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});
