import {PresentationFile,D,FileBlob} from './common.mjs';
import fs from 'node:fs';
const path=process.argv[2]||D+'/native.pptx';
const slideDeck=await PresentationFile.importPptx(await FileBlob.load(path));
for(let [i,s] of slideDeck.slides.items.entries()){
 let img=await slideDeck.export({slide:s,format:'png',scale:1});
 fs.writeFileSync(D+'/show-'+(i+1)+'.png',new Uint8Array(await img.arrayBuffer()));
}
console.log('Saved previews for',slideDeck.slides.items.length,'slides.');

