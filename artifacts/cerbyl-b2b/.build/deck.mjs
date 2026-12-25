import fs from 'node:fs';
import {p,dir,D,root,PresentationFile,white,cream,gold,B,S,pos,typ,layout,txt,table,notes,roleLayout,titleSlot,screenshot} from './common.mjs';
const c=layout('Opening',1,[
 ['Title','title',pos(61,251,449,104),typ(61,{bold:true,color:gold,wrap:'none'})],
 ['Subtitle','subtitle',pos(297,357,309,43),typ(17.5,{bold:true,wrap:'none'})]
]);
const standard=layout('School overview',2,[titleSlot()]);
const two=layout('Four steps',3,[titleSlot(30,35,900)]);
const left=roleLayout('Role with artwork on the right',5);
const right=roleLayout('Role with artwork on the left',4);
const flow=layout('Course Tutor',4,[titleSlot(44,43,903,'left')]);
fs.writeFileSync(D+'/notes.jsonl','');
const org='backend/routes/institution/company.py, create_class, update_classroom and class_work.';
const auth='backend/routes/institution/helpers.py, _active_section_ids, _file_section and _accessible_section.';
const report='backend/routes/institution/pilot.py, section_report and centre_report.';
const design='Cerbyl B2B product brief, proposed school hierarchy and role permissions.';
const how='docs/class-studio.md, Run a class and Content and access.';
const license='backend/scripts/company_license.py, operator seat and expiry settings.';
const staff='src/components/CompanyClasses.js, ClassForm and class work view.';
const library='backend/routes/institution/studio.py, teacher drafts, review and publication.';
const tutor='backend/services/course_context.py, course_sources and course_reference.';
const centred={alignment:'center'};
const mid={...centred,verticalAlignment:'middle'};
const emph={bold:true,color:gold};
let s=c('cerbyl','for schools and centres');
notes(s,['How does a school give each teacher the right students and still keep personal study private? Follow one class through setup, a quiz and the teacher’s follow-up.'],[design,how]);

s=standard('Proposed school hierarchy');
let node=(name,value,x,y,w,h,pt,isGold=false)=>txt(s,name,value,x,y,w,h,pt,{...mid,bold:isGold,color:isGold?gold:white});
const rootNode=node('Platform owner','Super Admin',345,103,270,38,19,true);
const branch=(x,school,year,subject,students)=>{
 let adm=node('School administrator','School '+school+' Admin',x-173,189,346,34,17,true);
 let group=node('Group',year+' group',x-168,257,336,35,15);
 let cls=node('Class',subject+' class',x-168,323,336,35,15);
 let roster=node('Class membership','Teacher and '+students,x-198,391,396,34,14,true);
 for(let [a,b,k] of [[rootNode,adm,'elbow'],[adm,group,'straight'],[group,cls,'straight'],[cls,roster,'straight']]){
   // Each connector terminates at its relationship label. The two branches share the root.
   s.shapes.connect(a,b,{fromSide:'bottom',toSide:'top',kind:k,line:{style:'solid',fill:gold,width:1.55},tail:{type:'triangle',width:'med',length:'med'}});
 }
};
branch(264,'A','Class 10','Maths','Maths students');
branch(696,'B','Class 12','Physics','Physics students');
txt(s,'Scope','School admins would assign teachers and students to groups and classes.',88,464,784,58,13.5,centred);
notes(s,['The Cerbyl owner would appoint an admin for each school. The two branches illustrate how a school could group classes by year.','The live workspace uses classes or cohorts. A separate group above classes and a cross-school admin console are proposed additions.'],[design,'backend/models/institution.py, Organization, Course, ClassSection and Enrollment.',auth]);

s=two('How a class runs');
const ways=[
 [37,132,314,'01. Class setup','The school admin creates a class, picks a teacher and adds students.'],
 [619,132,305,'02. Assignment','The teacher shares a handout and checks the quiz before assigning it.'],
 [37,316,314,'03. Student practice','Students check the handout and retry missed questions.'],
 [619,316,305,'04. Follow-up','The teacher sees who needs help. The school admin can compare results across classes.']
];
for(let [x,y,w,h,b] of ways){
 txt(s,'Panel heading',h,x,y,w,45,21,{typeface:S,color:gold,...centred});
 txt(s,'Workflow',b,x,y+50,w,127,13.5,centred);
}
notes(s,['Use one class for the demonstration. A file becomes available when the teacher publishes it, while the draft quiz stays private until the teacher assigns it.'],[how,org,report]);

s=standard('How Cerbyl handles a submission');
const archNode=(name,cx,y,w,h,value,detail)=>{
 const nd=txt(s,name,value,cx-w/2,y,w,h,15.5,{...mid,...emph});
 txt(s,'Data flow description',detail,cx-w/2-6,y+h+5,w+12,80,13,centred);
 return nd;
};
const a=archNode('Student workspace',165,141,238,37,'Student workspace','A student submits a quiz for a specific class.');
const b=archNode('Server check',480,141,230,37,'Access check','The server checks that the student belongs to the school and the class.');
const c1=archNode('Class records',795,141,218,37,'Class record','Cerbyl saves the first attempt and any retry separately.');
for(let [from,to] of [[a,b],[b,c1]])s.shapes.connect(from,to,{kind:'straight',fromSide:'right',toSide:'left',line:{style:'solid',fill:gold,width:1.7},tail:{type:'triangle'}});
txt(s,'Panel heading','Who sees the result?',80,291,800,38,20,{typeface:S,...centred,...emph});
txt(s,'Reporting access','The student sees their own feedback. The assigned teacher sees class results. The school admin can compare classes in the Centre report.',100,346,760,78,14,centred);
txt(s,'Privacy boundary','Private notes and tutor chats stay out of class reports.',76,455,808,54,14,{...emph,...centred});
notes(s,['The institution service checks membership against the school and class before accepting work. Class results come from submissions, practice attempts and activity progress.','If the school admin hands a class to someone else, the previous teacher loses teaching access.'],[auth,report,'backend/routes/institution/learning.py, checkpoint submission and retry.',how]);
s=left('Super Admin',
 'Managing schools',
 'The Cerbyl owner would appoint an admin for each school and transfer that role when staff change.',
 'Proposed school directory',
 'Selecting a school would show its admin, available seats and renewal date. The owner could update access there.',
 'Available today',
 'Cerbyl operators can set licence terms and seat limits. The platform dashboard shows usage and rate limits.');
notes(s,['Explain which controls the operator already has. The licence tool works with one organisation at a time. The proposed directory would bring schools and their admins together.','Teaching permissions still depend on a class assignment.'],[design,license,'src/App.js, admin analytics, API usage and rate limit routes.',auth]);

s=right('School Admin',
 'Organising a school',
 'Admins can invite people individually or from a list. They can create classes today. With the proposed Groups feature, they could also create year groups.',
 'Setting up the roster',
 'In “New class”, the admin picks one teacher and adds students. They can reopen “Teacher & students” to add learners or change the teacher.',
 'Reviewing class work',
 '“View work” shows resources and submissions. The Centre report compares classes.');
notes(s,['Start with accepted invitations. Admins can invite people individually or import a list of email addresses.','Class work includes published resources and submitted answers. The school report excludes private notes and conversations.'],['src/pages/CompanyWorkspace.js, invitations and Classes.',staff,org,report,design]);

s=standard('Who can see each class?');
txt(s,'Example introduction','Two teachers at the same school share some students. The school admin sets a separate roster for each class.',84,119,792,68,15,centred);
table(s,[['Class','Teacher','Students','Access to class work'],['Maths','Teacher A','X, Y and Z','Maths work for all three students'],['Physics','Teacher B','X and Y','Physics work for X and Y only']],61,212,[141,144,166,387],[51,65,65],14);
txt(s,'Result','X and Y see both classes. Only Teacher A has Z on the roster.',87,432,786,68,14,{...centred,...emph});
notes(s,['To move a class to a new teacher, open Teacher & students and save the change. The former teacher loses teaching access to that class.','This example assumes that each teacher has only the assignment shown and neither holds a school admin role.'],['Cerbyl B2B brief, example with teachers A and B and students X, Y and Z.',staff,auth]);

s=left('Teacher',
 'Preparing classwork',
 'In My classes, the teacher chooses a class and shares a resource. They can write an activity or ask AI to draft one from that resource.',
 'Reviewing an assignment',
 'The teacher reviews notes, flashcards, learning paths or quizzes against the source. Each draft stays private until the teacher assigns it.',
 'Planning the next lesson',
 'Teachers can grade work and give feedback. Class results show who finished and which topics need another lesson.');
notes(s,['Use the review screen to check the selected class and answer key. A published copy stays independent of changes to the teacher’s original.','Teachers can set up a batch for themselves. Only the school admin can transfer it to another teacher.'],[how,library,'backend/routes/institution/company.py, create_section and update_classroom.','backend/routes/institution/assignments.py, grading and feedback.',report]);

s=right('Student',
 'Finding the next task',
 'The “Today” tab in My learning shows students their next task and lets them resume an assignment or respond to a teacher.',
 'Studying with class resources',
 'Students can ask Course Tutor about a handout. In ContextHub, they can use the same file to make private notes, flashcards and quizzes.',
 'Learning from a mistake',
 'In Practice, students can review an explanation alongside its source, retry missed questions and open Weak Areas to plan what to study.');
notes(s,['Show the difference between submitting a class response and saving a private copy of an activity. Only the class response goes into class reports.'],[how,'Cerbyl laptop demo, student-study-session/25-add-to-context.png and 08-context-deck.png.','Cerbyl laptop demo, class-studio-laptop/06-plan.png, quiz-retry.png and quiz-weakness.png.']);

s=flow('How Course Tutor uses a handout');
for(const [i,h,b] of [
 [0,'1.  The student selects a source','The student chooses a published handout in their class and asks a question.'],
 [1,'2.  Cerbyl checks access','For every question, the server verifies chat ownership, class access and publication status.'],
 [2,'3.  The tutor reads relevant passages','Cerbyl finds passages related to the question. If it cannot read the file, it asks for a text version.'],
 [3,'4.  The conversation stays private','The student sees the reply. Class reports show submitted work and progress, while the chat stays in the student’s account.']
]){
 const y=118+i*101;
 txt(s,'Panel heading',h,372,y,556,26,14,emph);
 txt(s,'Tutor workflow',b,398,y+28,524,71,13);
}
notes(s,['For example, ask why taking a blue marble out of a bag changes the chance of drawing a green one. The handout gives three green marbles among seven remaining, so the probability is 3/7.','A student can also make a personal copy in ContextHub. Live access checks here refer to Course Tutor.'],[tutor,how,'Cerbyl laptop demo, student-study-session/04-course-tutor.png.']);

s=standard('A student corrects a quiz answer');
txt(s,'Quiz example','Three of the 10 counters in a bag are yellow. In the demo, a student first answers 1/2, then checks the explanation and corrects the answer to 3/10.',65,111,830,69,14.5,centred);
screenshot(s,'quiz-retry','Student review for the Counting outcomes quiz showing the original answer of 1/2, correct answer of 3/10 and successful retry.',131,175,698,[326,164,866,414]);
notes(s,['Ask which number belongs in the denominator. All ten counters are possible draws, and three are yellow.','The first attempt remains 2 out of 3 correct. The retry records the correction separately. These are demonstration accounts.'],['Cerbyl laptop demo, class-studio-laptop/quiz-review.png, quiz-first-attempt.png and quiz-retry.png.']);

s=standard('What the teacher sees after a retry');
txt(s,'Quiz completion','One of two students finished the quiz. The teacher sees the first score of 2 out of 3 and the successful retry as separate results.',65,105,830,81,14,centred);
screenshot(s,'quiz-class-report','Teacher report for the same demo quiz. One of two students completed it. First attempt accuracy was 66.7% and one missed answer was corrected.',64,196,832,[329,330,1080,300]);
txt(s,'Follow-up','The teacher can ask the student, “Why did you choose 10 as the denominator?”',91,449,778,71,13.5,{...centred,...emph});
notes(s,['The first score remains 66.7% because 2 divided by 3 rounds to 66.7% at one decimal place. Follow up separately with the student who has yet to finish.','One completed attempt gives the teacher a reason to check in with those two students. It does not establish a class-wide pattern.'],['Cerbyl laptop demo, class-studio-laptop/quiz-class-report.png, Counting outcomes quiz 027530.',report]);

s=standard('Permissions by role');
table(s,[
 ['Role','Scope','What they can do','What they can see'],
 ['Super Admin','All schools','Set licence terms now and appoint school admins under the proposed model.','Platform usage and licence details'],
 ['School Admin','Teachers and students in their school','Create classes and assign teachers and students. Groups are proposed.','Published resources, submissions and school reports'],
 ['Teacher','Students in their own classes','Create their own classes, assign work and give feedback.','Completion, common mistakes and retries'],
 ['Student','Their own work','Study class materials, submit work and try again.','Their assignments, feedback and private study tools']
],51,115,[154,197,282,225],[46,80,95,82,82],12.5);
notes(s,['A person who holds more than one role may have additional permissions. For example, a school admin who also teaches a class has teaching rights in that class.','Reports keep objective quiz results separate from AI estimates for written responses. Private chats and personal drafts stay outside class reporting.'],[design,license,org,auth,how,report]);
await (await PresentationFile.exportPptx(p)).save(D+'/native.pptx');
console.log('Saved '+p.slides.items.length+' slides.');

