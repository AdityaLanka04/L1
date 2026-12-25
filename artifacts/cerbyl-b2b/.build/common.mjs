import fs from 'node:fs';
import {GlobalFonts} from '@napi-rs/canvas';
export const D='/Users/adityalanka/BrainwaveAI/artifacts/cerbyl-b2b/.build',dir='/Users/adityalanka/BrainwaveAI/artifacts/cerbyl-b2b',root='/Users/adityalanka/BrainwaveAI',sk='/Users/adityalanka/.codex/plugins/cache/openai-primary-runtime/presentations/26.1221.11919/skills/presentations/container_tools';
for(const k of fs.readdirSync(D+'/fonts')) GlobalFonts.registerFromPath(D+'/fonts/'+k);
export const {Presentation,PresentationFile,FileBlob}=await import('@oai/artifact-tool');
export const {makeSpeakerNotesParagraphs,finalizePresentation}=await import(sk+'/artifact_tool_utils.mjs');
export const {defineLayoutSlot,fillLayoutSlot}=await import(sk+'/native_layout_slots.mjs');
export const fontPolicy={basis:'user_request',families:['Inter','Josefin Sans'],requestQuote:'use my design only'};
export const white='#FFFFFF', gold='#E9C78C', cream='#FAECD3', S='Josefin Sans', B='Inter';
export const pos=(left,top,width,height)=>({left,top,width,height});
export const typ=(size,opts={})=>({typeface:B,fontSize:size+'pt',bold:false,alignment:'left',verticalAlignment:'top',color:white,autoFit:'none',wrap:'square',insets:0,...opts});
export const titleStyle=typ(34,{typeface:S,color:gold,bold:true,alignment:'center',wrap:'none'});
export const p=Presentation.create({slideSize:{width:960,height:540}});
const masters=new Map();
export function layout(name,art,spec){
 let m=masters.get(art);
 if(!m){
  m=p.masters.add(['','Cerbyl cover','Cerbyl corners','Cerbyl leaves','Cerbyl orbit','Cerbyl triangle'][art]);
  m.background.fill='#000000';
  // The supplied full-canvas illustration sits behind native slide content on its own master.
  m.images.add({name:'Cerbyl artwork',blob:fs.readFileSync(D+'/bg-'+art+'.png'),contentType:'image/png',fit:'contain',position:pos(0,0,960,540),alt:'Original Cerbyl presentation artwork'});
  masters.set(art,m);
 }
 const l=p.layouts.add(name);l.setParentLayoutId(m.id);
 const slots=spec.map(([name,type,position,style],index)=>defineLayoutSlot(l,{name,type,index,position,style}));
 return (...texts)=>{
   if(texts.length!==slots.length) throw Error(name+' slot mismatch');
   const slide=p.slides.add({layoutId:l.id});
   slots.forEach((s,i)=>{if(s.placeholderType==='title'&&texts[i].endsWith('.'))throw Error('Title'); fillLayoutSlot(slide,s,texts[i])});
   slide.artNo=art;return slide;
 };
}
export function txt(s,name,value,x,y,w,h,size,opts={}){
 if(/^(Title|Subtitle|Panel heading)$/.test(name)&&value.endsWith('.'))throw Error(value);
 const b=s.shapes.add({name,geometry:'textbox',position:pos(x,y,w,h),fill:'none',line:{style:'solid',fill:'none',width:0}});
 b.text=value;b.text.style=typ(size,opts);return b;
}
export function notes(s,cues,sources){
 let a=[0,1,4,10,11,15][s.artNo];
 const item={cues,sources:[...sources,'Cerbyl_Presentation.pdf, page '+a+' (original artwork and layout).']};
 s.speakerNotes.text=makeSpeakerNotesParagraphs(item);
 fs.appendFileSync(D+'/notes.jsonl',JSON.stringify(item)+'\n');
}
export function table(s,data,x,y,widths,heights,pt=13){
 let n=data.length,m=widths.length;
 let a=s.tables.add({rows:n,columns:m,values:data,left:x,top:y,width:widths.reduce((a,b)=>a+b),height:heights.reduce((a,b)=>a+b),columnWidths:widths});
 a.styleOptions={headerRow:false,firstColumn:false,bandedRows:false,bandedColumns:false,totalRow:false,lastColumn:false};
 const b={style:'solid',fill:'#E7E7E7',width:1};
 for(let i=0;i<n;i++){
  a.rows[i].height=heights[i];
  for(let j=0;j<m;j++){
   const cell=a.getCell(i,j);let emph=i===0||j===0;
   cell.fill='#000000';cell.anchor='center';cell.margins={left:11,right:9,top:4,bottom:4};
   cell.borders={left:b,right:b,bottom:b,top:b};
   cell.text.style=typ(pt,{color:emph?gold:white,bold:emph,verticalAlignment:'middle'});
  }
 }
 return a;
}
export function screenshot(s,file,alt,x,y,w,box){
 let [left,top,width,height]=box;
 const im=s.images.add({blob:fs.readFileSync(root+'/artifacts/class-studio-laptop/'+file+'.png'),contentType:'image/png',alt,position:pos(x,y,w,w*height/width),fit:'cover'});
 im.crop={left:left/1440,top:top/900,right:1-(left+width)/1440,bottom:1-(top+height)/900};
}
export function titleSlot(x=38,y=32,w=884,alignment='center'){
 return ['Title','title',pos(x,y,w,61),{...titleStyle,alignment}];
}
export function roleLayout(name,art){
 const side=art===5, x=side?68:371, w=side?498:542;
 const spec=[titleSlot(side?66:47,47,805,'left')];
 for(let i=0;i<3;i++){
   let y=127+i*121;
   spec.push(['Panel heading','body',pos(x,y,w,29),typ(15,{color:gold,bold:true})]);
   spec.push(['Description '+(i+1),'body',pos(x,y+33,w,84),typ(14)]);
 }
 return layout(name,art,spec);
}

