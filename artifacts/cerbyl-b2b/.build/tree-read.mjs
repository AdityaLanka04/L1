import {D,dir,PresentationFile,FileBlob} from './common.mjs';
import fs from 'node:fs';
export const input=dir+'/presentation/Cerbyl-B2B.pptx';
export const pres=await PresentationFile.importPptx(await FileBlob.load(input));
export const view=async (pres,id)=>{
 const slide=pres.slides.getItem(1);
 const inspected=(await pres.inspect({select:'$.slides[1]',include:['id','index','layout','title','elements.id','elements.kind','elements.name','elements.text','elements.isPlaceholder','notes.text']})).records[0];
 fs.writeFileSync(D+'/'+id+'-inspect.json',JSON.stringify(inspected));
 fs.writeFileSync(D+'/'+id+'-layout.json',await (await slide.export({format:'layout',detail:'full'})).text());
 fs.writeFileSync(D+'/'+id+'.png',new Uint8Array(await (await slide.export({format:'png',scale:1.5})).arrayBuffer()));
 return inspected;
}
export const before=await view(pres,'tree-original');
console.log(before.layout,before.elements.map(o=>[o.name,o.kind,o.text]));
console.log(pres.slides.getItem(1).layout.placeholders.summary());

