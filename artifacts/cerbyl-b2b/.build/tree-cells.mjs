import {dir,D,FileBlob,PresentationFile} from './common.mjs';
const deck=await PresentationFile.importPptx(await FileBlob.load(dir+'/presentation/Cerbyl-B2B-Expanded-Hierarchy.pptx'));
const changes=[[6,2,3],[12,4,3]];
for(const [i,r,c] of changes){
  const tb=deck.slides.getItem(i).tables.items[0];
  tb.cells.set(0,0,'First cell test');
  tb.cells.set(r,c,'Last cell test');
}
await (await PresentationFile.exportPptx(deck)).save(D+'/test-tables.pptx');
const test=await PresentationFile.importPptx(await FileBlob.load(D+'/test-tables.pptx'));
for(const [i,r,c] of changes){
 const tb=test.slides.getItem(i).tables.items[0];
 if(tb.getCell(0,0).text.toString()!=='First cell test'||tb.getCell(r,c).text.toString()!=='Last cell test')throw Error('Cell failed');
 console.log('Test copy slide',i+1,'table edits persisted.');
}
