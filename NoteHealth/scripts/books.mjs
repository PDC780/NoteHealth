import fs from 'node:fs';
import {Workbook,SpreadsheetFile} from '@oai/artifact-tool';
const data=JSON.parse(fs.readFileSync(process.argv[2],'utf8'));
for(const [file,tabs] of Object.entries(data)){
 const b=Workbook.create();
 for(const [name,values] of Object.entries(tabs)){
  const s=b.worksheets.add(name),n=values[0].length;
  const r=s.getRangeByIndexes(0,0,values.length,n);
  r.values=values;r.format.columnWidth=23;r.format.rowHeight=24;
  const h=s.getRangeByIndexes(0,0,1,n);h.format.fill='#17455B';h.format.font={bold:true,color:'#FFFFFF'};
  s.freezePanes.freezeRows(1);
  for(let i=0;i<n;i++)s.getRangeByIndexes(0,i,values.length,1).format.columnWidth=['summary','source','evidence','Показатель','Памятка','Пояснение','field_sources'].includes(values[0][i])?78:30;
  if(['Каталог','Новые 100'].includes(name)){
   for(const [i,width] of [30,16,18,33,23,15,25,54,36,31,48,48,17,54].entries())s.getRangeByIndexes(0,i,values.length,1).format.columnWidth=width;
   r.format.wrapText=true;r.format.rowHeight=75;
   s.getRangeByIndexes(1,5,values.length-1,1).setNumberFormat('#,##0');
   s.freezePanes.freezeColumns(2);
  }
  if(values.length>1)s.tables.add(r,true);
 }
 b.recalculate();
 console.log((await b.inspect({kind:'table',range:'Сводка!A1:B4',include:'values'})).ndjson);
 const preview=await b.render({sheetName:tabs['Каталог']?'Каталог':'Сводка',range:tabs['Каталог']?'E1:I5':'A1:B9',scale:1});
 fs.writeFileSync(process.argv[2]+(tabs['Каталог']?'.main.png':'.png'),new Uint8Array(await preview.arrayBuffer()));
 await (await SpreadsheetFile.exportXlsx(b)).save(file);
}
