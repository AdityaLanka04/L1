import {pres,view,before} from './tree-read.mjs';
import {D,dir,txt,gold,white,PresentationFile,makeSpeakerNotesParagraphs} from './common.mjs';
import fs from 'node:fs';
import JSZip from 'jszip';
const s=pres.resolve(before.id);
const heading=before.elements.find(el=>el.name==='Title');
if(!heading||heading.text!=='Proposed school hierarchy')throw Error('Check source slide');
for(const obj of before.elements)if(obj.id!==heading.id)pres.resolve(obj.id).delete();
const n=(id,str,x,y,w,h,size,color=white,bold=false)=>txt(s,id,str,x-w/2,y,w,h,size,{color,bold,alignment:'center',verticalAlignment:'middle',wrap:'none'});
// The two elbow connectors from each parent intentionally share a vertical stem.
// Their matching midpoints keep every sibling pair aligned across the tree.
function link(a,b,straight=false,width=1.36){
 s.shapes.connect(a,b,{kind:straight?'straight':'elbow',fromSide:'bottom',toSide:'top',
 line:{style:'solid',width,fill:gold},tail:{type:'triangle',width:'med',length:'med'}});
}
const owner=n('Cerbyl owner','Super Admin',480,97,260,38,19,gold,true);
const schools=[
 ['School A Admin',249,[
   ['Class 11 group',135,[['Maths','A',3],['Physics','B',2]]],
   ['Class 10 group',363,[['Science','C',6],['English','D',5]]]
 ]],
 ['School B Admin',711,[
   ['Class 12 group',597,[['Physics','E',8],['Chemistry','F',7]]],
   ['NEET group',825,[['Biology','G',6],['Chemistry','H',4]]]
 ]]
];
for(const [school,cx,groups] of schools){
 const admin=n(school,school,cx,172,330,34,17,gold,true);
 link(owner,admin,false,1.64);
 for(const [g,gx,classes] of groups){
   const group=n(school+' '+g,g,gx,245,211,32,15,white,true);
   link(admin,group,false,1.5);
   classes.forEach(([subject,code,count],index)=>{
     let x=gx+(index?54:-54);
     const course=n(g+' '+subject,subject,x,314,106,28,13.5,white);
     link(group,course);
     const teach=n('Teacher '+code+' assignment','Teacher '+code,x,370,106,28,13,gold,true);
     link(course,teach,true);
     n('Teacher '+code+' enrolment',count+' students',x,399,106,28,12,white);
   });
 }
}
n('Class 11 example','Students X and Y take both Class 11 subjects. Z takes only Maths with Teacher A.',480,460,824,43,13.5);
const details={cues:[
 'The proposed Super Admin manages both schools. Each school admin creates groups and classes, then assigns a teacher and enrols students for each class.',
 'Follow the Class 11 branch in School A. X and Y study both Maths and Physics. Z studies only Maths, so Teacher B cannot see Z’s work. Slide 7 shows these rosters side by side.',
 'The schools, subjects and roster sizes are examples. Class rosters exist today. The cross-school directory and the separate group level are proposed.'
],sources:['Cerbyl B2B product brief, school hierarchy and example rosters for Teacher A and Teacher B.','backend/models/institution.py, Organization, ClassSection and Enrollment.','backend/routes/institution/helpers.py, _active_section_ids and _accessible_section.','Cerbyl_Presentation.pdf, page 4 (original artwork and layout).']};
s.speakerNotes.text=makeSpeakerNotesParagraphs(details);
fs.writeFileSync(D+'/tree-notes.json',JSON.stringify(details));
await view(pres,'tree-updated');
await (await PresentationFile.exportPptx(pres)).save(D+'/tree-edit.pptx');
// Only the targeted slide and its notes change. Keep the original fonts, images, slide masters
// and other slide/notes parts verbatim to avoid reserialising the rest of the user's deck.
const original=await JSZip.loadAsync(fs.readFileSync(dir+'/presentation/Cerbyl-B2B.pptx'));
const edited=await JSZip.loadAsync(fs.readFileSync(D+'/tree-edit.pptx'));
for(const name of ['ppt/slides/slide2.xml','ppt/notesSlides/notesSlide2.xml']){
 const blob=await edited.file(name).async('nodebuffer');
 if(/\br:(?:id|embed|link)="/.test(blob.toString())) throw Error('Check relationships: '+name);
 original.file(name,blob);
}
fs.writeFileSync(D+'/tree-candidate.pptx',await original.generateAsync({type:'nodebuffer',compression:'DEFLATE'}));
