// Run from project root with Playwright and Python dependencies installed.
import {chromium} from 'playwright'
import {spawn} from 'node:child_process'
import assert from 'node:assert/strict'
const server=spawn(process.env.NH_PYTHON||'python',['-c',`
import tempfile,threading,uvicorn
from pathlib import Path
import catalog,transfer,viewer
tmp=tempfile.TemporaryDirectory()
catalog.ROOT=Path(tmp.name)
with transfer.database() as db:catalog.put(db,'laptops',dict(laptop_id='DEMO',model='Demo'))
threading.Thread(target=uvicorn.run,args=(transfer.desktop,),kwargs=dict(host='127.0.0.1',port=8766),daemon=True).start()
threading.Thread(target=uvicorn.run,args=(transfer.phone,),kwargs=dict(host='127.0.0.1',port=8767),daemon=True).start()
viewer.HTTPServer(('127.0.0.1',8765),viewer.Handler).serve_forever()
`],{stdio:'inherit'})
let browser
try{
 browser=await chromium.launch()
 const pc=await browser.newPage(),mobile=await browser.newPage({viewport:{width:390,height:844},isMobile:true})
 for(const p of [pc,mobile]){p.setDefaultTimeout(15000);p.on('pageerror',console.error)}
 for(let i=0;i<40;i++){try{await pc.goto('http://127.0.0.1:8765/?id=DEMO');break}catch{await new Promise(r=>setTimeout(r,150))}}
 await pc.getByText(/Подключить телефон и/).click()
 await pc.click('#start')
 await pc.waitForSelector('#qr')
 const url=await pc.textContent('#url'),code=await pc.textContent('#code')
 await mobile.goto(url+'#'+code)
 await mobile.click('#join')
 await pc.click('#approve')
 await mobile.waitForSelector('#shoot')
 await mobile.context().setOffline(true)
 await mobile.setInputFiles('#files','wifi/icon.png')
 await mobile.waitForFunction(()=>document.querySelector('#queue').textContent.includes('1')||document.querySelector('#notice').textContent.includes('очеред'))
 await mobile.context().setOffline(false)
 await mobile.reload()
 await pc.waitForSelector('#gallery img')
 await mobile.waitForSelector('#gallery img')
 await mobile.setInputFiles('#camera','wifi/icon.png')
 await mobile.waitForFunction(()=>document.querySelector('#notice').textContent.includes('уже сохранён'))
 assert.equal(await pc.locator('figure').count(),1)
 assert(await mobile.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
 await mobile.click('#finish')
 await pc.waitForSelector('#start')
 await pc.click('#back')
 await pc.waitForSelector('img[src*="photos/DEMO/lid"]')
 await pc.waitForFunction(()=>document.querySelector('img[src*="photos/DEMO/lid"]').naturalWidth===512)
 console.log('Browser transfer passed')
}finally{await browser?.close();server.kill()}
