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
  assert.deepEqual(errors,[]);
  console.log('Valuation browser flow passed: empty market, CSV, price, download, invalidation, mobile layout.');
 }finally{await browser?.close();server.kill()}
})().catch(e=>{console.error(e);process.exitCode=1});
