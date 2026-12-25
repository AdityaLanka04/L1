import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import assert from 'node:assert/strict';
import { Workbook, SpreadsheetFile, FileBlob } from '@oai/artifact-tool';
const here=path.dirname(fileURLToPath(import.meta.url));
const root=path.resolve(here,'../..');
const out=path.join(root,'outputs','cerbyl-b2b-20261225');
const output=path.join(out,'Cerbyl-B2B-Features.xlsx');
const rows=[],refs=[];
let role;
const section = (area,source,data) => {
  refs.push([rows.length+6,source]);
  for (const item of data.trim().split('\n')) {
    const parts=item.split('|');
    assert.equal(parts.length,3,item);
    let [status,feature,scope]=parts;
    assert(['Y','N'].includes(status));
    rows.push([role,area,feature,status==='Y'?'Yes':'No',scope]);
  }
};
role='Super Admin';
section('Schools','Cerbyl B2B, slides 2, 5 and 13. Company workspace and platform admin pages.',`
N|Manage all schools in one directory|Owners can switch between their own schools. A platform directory is still missing.
N|Appoint an admin for each school|The creator owns the workspace. Super Admin has no screen to appoint a different owner.
N|Transfer a school to a new admin|Membership settings let schools change staff access. They cannot transfer ownership.
N|View available seats and renewal dates by school|The proposed directory would show each school’s admin, free seats and expiry date.
`);
section('Licensing','Cerbyl company licence utility and company membership service. B2B build report, Commercial operations.',`
Y|Set a school’s plan, seat limit and expiry date|An operator can set pilot, cohort or annual terms with the licence command.
Y|Renew a school licence|An operator extends the expiry date after arranging payment separately.
Y|Preview a seat change before saving|The check counts active members and seats reserved by pending invitations.
N|Edit school licences in the admin dashboard|Changing terms still requires the operator command.
N|Collect school payments online|School billing and renewals require manual invoicing.
`);
section('Monitoring','Cerbyl platform admin pages, Analytics, API Usage and Rate Limits. Pilot report utility and B2B workflow audit tests.',`
Y|Review platform and individual account usage|The analytics dashboard shows activity over a selected date range.
Y|Export usage reports to CSV|Exports cover platform activity, individual users and tool usage.
Y|Monitor AI provider usage|The API usage page shows usage by provider key.
Y|Monitor rate limits|The dashboard shows live limits, recent events and historical statistics.
Y|Produce a pilot report for a class|An operator can export participation, completion and grading data for a selected class.
Y|Compare teacher time before and during a pilot|The report uses teacher-supplied times for comparable tasks. Missing data stays blank.
`);
role='School Admin';
section('School setup','Cerbyl Company workspace, school creation and licence checks. B2B journey tests.',`
Y|Create a school or coaching centre workspace|The creator starts as the owner with a 30-day pilot and 25 seats.
Y|Switch between schools you own|The company selector appears when an account owns multiple workspaces.
N|Check seat use and expiry in the school portal|The server provides licence details. The current school screen lacks a licence panel.
`);
section('Groups','Cerbyl B2B, slides 2 and 6. Company workspace, class form and school membership model.',`
N|Create groups for grades or exam batches|Class 11, Class 12 and NEET are examples of proposed groups above classes.
N|Place several subject classes under a group|Maths and Physics can be separate classes. They cannot share a Class 11 parent group.
N|Assign teachers to a group|The admin currently selects a teacher for each class individually.
N|Enrol students across a group|The admin must add students to each subject class separately.
`);
section('Invitations','Company workspace, Invitations. Company invitation service and B2B journey tests.',`
Y|Invite teachers and students by email address|Select the person’s role and generate a link tied to their email address.
Y|Include a class in a student invitation|The student joins the selected class on acceptance or can join a class later.
Y|Import invitation addresses from CSV|Choose a role and import up to 200 addresses from an email column.
Y|Validate an invitation list before saving|The school keeps its existing invitations if the import fails validation.
Y|Copy a personal invitation link|The admin can share the link through a channel of their choice.
N|Send invitation emails automatically|Cerbyl creates the links. An admin or teacher still has to deliver them.
Y|Review invitation history and revoke links|The history shows the recipient, role and status. Revocation cancels a pending link.
`);
section('Classes','Company workspace, Classes and Teacher & students. B2B journey tests, owner class setup and teacher access.',`
Y|Create a class with a teacher and students|Name the class, choose one instructor and tick the students in the same form.
Y|Find students by name or email|Larger rosters include a search box and identify existing class members.
Y|Add more students to an existing class|Open Teacher & students and select additional school members.
Y|Give teachers overlapping student rosters|Teacher A can teach X, Y and Z in Maths while Teacher B teaches only X and Y in Physics.
Y|Replace a class teacher|The new teacher takes over. The previous teacher loses teaching access to that class.
N|Remove one student from a class in the portal|The form locks existing enrolments. It only allows additions.
N|Assign multiple teachers to the same class|A class has one instructor. There are no separate co-teacher permissions.
N|Archive and restore classes in the portal|The server supports both actions. The Classes screen has no archive or restore control.
`);
section('People and records','Company workspace and Company service, member status, audit history and roster export.',`
N|Deactivate or restore a member in the portal|The server supports membership changes. The admin screen lacks these controls.
N|Download a school roster from the portal|A CSV export exists on the server. The school screen has no download action.
N|Review the school audit log in the portal|The server records changes. The portal only displays invitation history.
`);
section('Work review','Company workspace, View work. Owner class work endpoint and B2B journey tests.',`
Y|Inspect published teacher resources|View work lists the links and uploaded files that a teacher shared with the class.
Y|Preview assigned study content|Open the version that students received in the selected class.
Y|Review submitted student work|The admin can read submitted answers and download files. Private drafts stay hidden.
Y|Inspect quiz answers and marks|Expand a student’s recorded attempt to see the prompts, responses and score.
`);
section('Centre report','Company workspace, Centre report and View results. Classroom study assignments guide, Run a class.',`
Y|Count distinct students across active classes|A student in two active classes counts once in the school total.
Y|Compare completion by class|The report compares completed tasks with the number assigned to enrolled students.
Y|Compare first-attempt quiz accuracy|The report shows the percentage correct and how many answers support it.
Y|Find chapters to revisit across classes|Each class highlights chapters where students need more practice.
Y|Open a class report from the school summary|View results shows the class breakdown, including separate AI estimates.
`);

role='Teacher';
section('Class setup','Teacher dashboard, Create a class and Batch setup. B2B workflow audit tests.',`
Y|View assigned classes and teaching schedule|The dashboard lists the teacher’s classes, upcoming sessions and work to grade.
Y|Create a class under your own name|Choose a school and enter a course code, course title, class name and optional schedule.
Y|Set up a batch and assign its first practice|The guided flow covers class selection, students, a resource and chapter questions.
Y|Add existing school students to your batch|The teacher can select active students from the same school.
Y|Invite new students directly to a batch|Enter student email addresses and copy the invitation links.
Y|Replace a pending batch invitation|The teacher can generate a replacement link for a student who has not joined.
Y|Review the class roster and engagement|Each student’s row shows progress, mastery and recent activity.
Y|Record attendance by date|Mark students present, late, absent or excused and save the register.
Y|Post an announcement to the class|Enrolled students see the announcement on their dashboard.
`);
section('Resources','Class workspace, Materials. Learning workspace, Lessons. Class material and learning services.',`
Y|Upload a class file|A file up to 50 MB becomes available to the class as soon as the teacher publishes it.
Y|Share a resource by URL|Teachers can share a link to a document, slide deck, video or other reading.
Y|Reuse a published resource for practice|Select existing class material during batch setup or study assignment creation.
Y|Write and order lessons|Set the objective, lesson text, source link, position and estimated reading time.
Y|Edit, publish and archive lessons|Drafts remain private. Students see the lessons published to their class.
`);
section('Study assignments','Classroom study assignments guide, Run a class. Class Studio and Class Studio tests.',`
Y|Ask Course Tutor about class materials|The teacher can select published resources and start a private chat from Study assignments.
Y|Write a study assignment manually|Start with a blank activity and add content without calling an AI provider.
Y|Generate notes from a class resource|Select a chapter or topic to create a draft for teacher review.
Y|Generate flashcards from a class resource|The draft contains question and answer pairs that the teacher can edit.
Y|Generate a quiz from a class resource|The draft includes choices, answer keys, explanations and source references.
Y|Generate a learning path from a class resource|The teacher reviews the sequence of steps before assigning it.
Y|Save and edit a private draft|Students can see the published resource while the assignment remains a draft.
Y|Review the class, deadline and content|The teacher confirms the reviewed version before assigning it to students.
Y|Keep a fixed copy of the published version|Later edits to the teacher’s personal original leave the assigned version unchanged.
Y|Archive a study assignment|Teachers can withdraw an activity from the active list.
`);
section('Library imports','Classroom study assignments guide, Content and access. Teacher library service and class study editor.',`
Y|Assign a copy of personal notes|The teacher can edit the copied note before publishing it to a class.
Y|Assign a saved flashcard set|The teacher can review the cards and publish a classroom copy.
Y|Turn Question Bank items into a class quiz|Import up to 20 text-only multiple-choice questions with usable answer keys.
N|Keep diagrams in imported quiz questions|The importer skips questions that depend on figures.
N|Import non-MCQ Question Bank items|Written questions need a separate assignment or reflection.
Y|Assign a saved learning path|The class receives a copy of the original path steps.
Y|Turn a Knowledge Map into a learning path|The importer converts the map to ordered steps.
Y|Use ContextHub documents for assignments|The teacher can select a processed document and use its extracted text.
Y|Turn Study Workspace files into notes|Import the extracted text from a processed study resource for the class.
Y|Turn a saved Study paper into a class quiz|The editor accepts up to 20 text-only multiple-choice questions with usable keys.
Y|Use a saved slide deck as source material|The importer uses extracted slide text. It does not keep the original layout.
Y|See which items the import skipped|The editor reports omissions due to format or size limits.
`);
section('Coursework','Teacher dashboard and Assignments page. Assignment service and classroom workflow tests.',`
Y|Create coursework with instructions and a rubric|Choose practice, quiz, problem set, reflection or writing and describe the marking criteria.
Y|Set marks, weight and expected work time|The assignment stores possible points, grade weight and estimated minutes.
Y|Schedule availability and deadlines|Set the opening time and due date for a class assignment.
Y|Set attempt and resubmission rules|The teacher can limit attempts and allow students to submit revised work.
Y|State the assignment’s AI policy|Students see whether the teacher chose guided, open or restricted use.
N|Enforce the AI policy across personal tools|The assignment displays the rule. Personal AI tools do not enforce it across the account.
Y|Draft, publish, edit and archive coursework|Teachers control assignment visibility and can update instructions.
`);
section('Practice','Learning workspace, Checkpoints and Quality reports. Batch setup and checkpoint validation tests.',`
Y|Write questions with explanations and sources|Each multiple-choice question includes options, a correct answer and a source reference.
Y|Check draft questions before publication|The teacher can edit a draft and must approve the answer key before publishing.
Y|Add an optional written reflection|The teacher supplies a prompt and rubric for a separate AI estimate.
Y|Revise a quiz while preserving earlier results|The teacher can create a revised copy and retire the old checkpoint.
Y|Resolve questions flagged by students|Inspect the original answers, publish a correction and close the report.
`);
section('Grading','Teacher dashboard, Gradebook and assignment history. B2B journey and workflow audit tests.',`
Y|Find submissions waiting for a grade|Open submitted work from the dashboard or the selected class assignment.
Y|Score work and publish feedback|Students receive the teacher’s score and comments on submitted work.
Y|Review grades and earlier submissions|Submission history keeps earlier work and feedback after a resubmission or grade change.
Y|View the weighted class gradebook|The gradebook lists students, assignment results and weighted averages.
Y|Export class grades to CSV|Export grades gives the teacher a spreadsheet of results for one class.
N|Sync grades with an external LMS|The teacher can export a file. Automatic grade transfer is still missing.
`);
section('Class reports','Batch report and Teaching signals. Pilot report service and B2B journey tests.',`
Y|Track completion for each assignment|The class report compares completed work with the active roster.
Y|Check individual study progress|See each student’s progress through notes, flashcards and learning path steps.
Y|Compare first attempts with retries|The report preserves the original score and shows how students did on the retry.
Y|Find common wrong answers|Review the first choices students made and the expected answer for each question.
Y|Find chapters that need reteaching|The rule requires two or more students with mistakes and at least 30% wrong first answers.
Y|Separate AI estimates from objective scores|The report lists written reflections apart from quiz results marked against the key.
Y|See where students need more explanation|The weekly briefing highlights low confidence and confident but incorrect answers.
Y|Find missing or overdue coursework|The teacher can open the student’s missing assignment and create a catch-up task.
`);
section('Follow-up','Learning workspace, Teaching signals and Follow-up. Learning follow-up service and B2B journey tests.',`
Y|Assign an individual follow-up|Send a private next step to one student with instructions and an optional due date.
Y|Review the response and decide what comes next|Resolve the task with feedback or ask the student to respond again.
`);

role='Student';
section('My day','Student dashboard, My learning and Today. Student plan service.',`
Y|See one recommended next action|Today identifies the next task, explains why it matters and estimates how long it will take.
Y|See work across enrolled classes|The plan collects lessons, assignments, study activities, practice and follow-ups.
Y|Open a class and read its updates|The dashboard shows enrolled classes, instructors, coursework and announcements.
Y|Check personal attendance and progress|Students can see their attendance, completed work and mastery summary.
Y|View your own class rank|Students can see their own standing without seeing classmates’ individual grades.
`);
section('Study library','Class library and Class Studio. Classroom study assignments guide, Run a class.',`
Y|Open a teacher’s resource or download a file|Study Library lists materials published to the selected class.
Y|Complete a lesson and rate confidence|Students can open the source and record how confident they feel after reading.
Y|Read assigned notes and review flashcards|The student opens the teacher’s published version and can reveal each card’s answer.
Y|Follow an assigned learning path|Completed steps remain saved when the student returns to the activity.
Y|Save a private copy of assigned material|Notes, flashcard sets and learning paths can be copied into the student’s personal tools.
`);
section('Course Tutor','Class Studio, Course Tutor. Course reference service and classroom study assignments guide, Content and access.',`
Y|Ask about a teacher’s published material|Choose up to 20 class resources for a private conversation.
Y|Ask a question from a study assignment|The tutor can use the assigned activity and its linked class resource.
Y|Use source text without re-uploading it|The server finds relevant passages in readable files and supported links.
Y|Get guidance when a source is unreadable|If no selected source is readable, the tutor requests a text version.
N|Read image-only scans in Course Tutor|Scans need a readable text version before the tutor can use them.
`);
section('ContextHub','Student Study Library and ContextHub workspace. Class file import and Class Studio tests.',`
Y|Copy a teacher’s file into private ContextHub|Add to ContextHub supports classroom PDF, DOCX, TXT and Markdown files.
Y|Reuse a previously imported file|Importing the same class file again can reuse its existing private copy.
N|Send a teacher’s URL directly to ContextHub|The class library offers direct import for supported uploads only.
N|Send a teacher’s PowerPoint directly to ContextHub|Class library import excludes PPTX files, even when Course Tutor can read their text.
Y|Ask questions about selected documents|Select resources in ContextHub to use them together in a private conversation.
Y|Create notes and cards from the same sources|The student can use the same selected documents for both study formats.
Y|Create a quiz or concept map from those sources|The student can generate practice or explore links between concepts in ContextHub.
`);
section('Submissions','Student dashboard, Assignments & feedback and submission history. Classroom draft and B2B workflow tests.',`
Y|Read instructions and success criteria|The assignment shows the due date, rubric, possible marks and AI guidance.
Y|Save an unfinished response privately|Teachers cannot read a draft or download its attachments before submission.
Y|Submit written work, a link or an attachment|Students can include text, a supporting link and a file up to 25 MB.
Y|Submit a revised attempt|Resubmission depends on the teacher’s settings and remaining attempts.
Y|Review feedback and submission history|Students can see their own earlier responses, marks and teacher comments.
`);
section('Practice','Checkpoint practice, Learning evidence and B2B journey tests. Classroom study assignments guide, Run a class.',`
Y|Take a teacher-approved quiz|Students select answers and can report how confident they feel.
Y|See the score against the teacher’s answer key|The first attempt receives an objective score that stays on record.
Y|Review mistakes with explanations and sources|Students can compare their answer with the key and open the linked material.
Y|Retry missed questions|One retry on a published quiz focuses on the missed questions and keeps the first result.
Y|Flag a question and read the teacher’s correction|Students can report an issue from the result and return to see the teacher’s response.
Y|Request AI feedback on a written reflection|The student can request a separate estimate when a teacher includes a written prompt.
Y|Respond to private follow-up work|Students explain what changed and can reply again if the teacher requests more work.
`);
section('Class progress','Student Progress, Analytics, Weak Areas and Activity Timeline. Class evidence service and retry tests.',`
Y|Review progress within a class|Progress brings together completed lessons, quiz results, assignments and feedback.
Y|Check class quiz results in Analytics|Students see how many questions they answered correctly out of all first-attempt answers.
Y|Find unresolved class mistakes in Weak Areas|Class evidence identifies topics to practise. A correct retry clears the matching weakness.
Y|See class work in Activity Timeline|Class events appear alongside the student’s personal learning history.
`);
role='Teacher & student';
section('Portal','Institution sidebar, profile and classroom pages. Join company, classroom navigation and profile tests.',`
Y|Accept an invitation with a Cerbyl account|The recipient signs in with the invited address to join the school and receive the role.
Y|Navigate a role-specific workspace|Teachers and students have separate destinations in the shared Cerbyl sidebar.
Y|Edit a profile and check memberships|Changing a name leaves the account’s role, school and class access unchanged.
Y|Send private class messages|Students can contact their teacher. Teachers can reply to students in their classes.
Y|Read classroom notifications|Open the related activity, mark updates as read and load older notifications.
Y|Recover work after switching views|The portal keeps supported drafts and quiz choices separate by account and activity.
Y|Search the All tools directory|Find a personal tool by name and open it from either portal.
N|Carry class sources into every tool automatically|Course Tutor uses class sources. Opening a personal tool does not automatically attach them.
`);
const tools=await fs.readFile(path.join(root,'src/pages/InstitutionTools.js'),'utf8');
const app=await fs.readFile(path.join(root,'src/App.js'),'utf8');
const toolsFound=[...tools.matchAll(/\['([^']+)', '(\/[^']+)'\]/g)].map(m=>[m[1],m[2]]);
assert.equal(toolsFound.length,28);
const scopes={
'Study workspace':'Organise personal syllabuses, chapters, study materials and papers.',
'AI Chat':'Ask a general question directly, with or without personal attachments.',
'ContextHub':'Keep a private collection of sources to use across study activities.',
'Notes':'Write and edit personal notes, including private copies of assigned notes.',
'Flashcards':'Create and review personal card sets, including saved class copies.',
'Question Bank':'Build question sets for practice. Teachers can import eligible items into a quiz.',
'Knowledge Map':'Explore connected concepts. Teachers can convert saved maps into class steps.',
'Learning Paths':'Build a personal study sequence or continue a private copy of an assigned path.',
'Slides':'Open the personal slide library. Teachers can use extracted text in class drafts.',
'Search Hub':'Search content available to the signed-in account.',
'Canvas':'Open the personal canvas for visual work.',
'Playlists':'Organise saved content into personal collections.',
'Analytics':'Review personal learning activity and available class quiz summaries.',
'Weak Areas':'Find topics that need practice using personal and class evidence.',
'Activity Timeline':'Review personal learning activity and recorded class events over time.',
'XP Roadmap':'Check personal experience points and milestones.',
'Learning Review':'Revisit past learning activity from the personal review page.',
'Statistics':'View personal study statistics.',
'Quiz Hub':'Browse quiz activities outside the assigned class practice list.',
'Solo Quiz':'Practise independently without submitting a class assignment.',
'Games':'Open the personal games collection.',
'Social Hub':'Open the Cerbyl community from either portal.',
'Friends':'View and manage personal connections.',
'Shared with me':'Find items other users have shared with this account.',
'Activity Feed':'Read community updates available to the signed-in account.',
'Quiz Battles':'Open competitive quizzes with other users.',
'Challenges':'Browse community challenges.',
'Leaderboards':'Open community rankings separately from private class progress.'
};
refs.push([rows.length+6,'Cerbyl All tools directory and application routes. These rows track access from both portals. Class publishing and reporting have separate entries.']);
for (const [i,[tool,link]] of toolsFound.entries()) {
  assert(app.includes('path="'+link+'"') || app.includes('path="'+link+'/*"'),link);
  assert(scopes[tool]);
  rows.push([role,i<12?'Tools · Study':i<21?'Tools · Practice':'Tools · Community','Open '+tool+' from All tools','Yes',scopes[tool]]);
}
role='Platform';
section('Access controls','Company, classroom and invitation services. B2B journey, classroom workflow and Class Studio tests.',`
Y|Keep school and class records separate|The server checks school membership and the teacher’s assignment or student’s enrolment.
Y|Block access when membership ends|Removing access prevents the account from reopening protected class records and files.
Y|Restrict an invitation to its recipient|Invitation links expire after seven days, match one email and cannot be reused.
Y|Enforce seat limits|Active members and unexpired pending invitations count towards the licence limit.
Y|Keep existing records readable after expiry|An expired licence blocks new classroom work while preserving access to records and exports.
Y|Separate school seats from personal AI allowances|A school seat does not automatically change the member’s personal AI allowance.
Y|Protect private study work|Class reports exclude personal notes, private chats and unsubmitted drafts.
Y|Recheck Course Tutor access on each question|The server verifies the chat owner, class access and publication of the selected materials.
Y|Preserve results when a submission is retried|Repeating a request after a lost connection does not create a duplicate attempt.
Y|Keep manual classroom work available without AI|Teachers can write and review drafts without an active generation provider.
Y|Record changes to school membership and licences|The server logs key changes even though the school portal lacks a full audit view.
`);
section('Integrations','Cerbyl B2B build report, Explicit boundaries. Current company onboarding, classroom routes and portal screens.',`
N|Sign in through a school’s identity provider|School-managed single sign-on is still missing from the B2B onboarding flow.
N|Sync accounts with the school directory|Automatic account creation and removal through SCIM are still missing.
N|Use dedicated native B2B mobile screens|The school, teacher and student workspaces currently run in the browser.
`);

const first=6, last=rows.length+5;
const totals=[rows.length,rows.filter(r=>r[3]==='Yes').length,rows.filter(r=>r[3]==='No').length];
const roles=[...new Set(rows.map(r=>r[0]))];
const distribution=roles.map(name=>[name,...['Yes','No'].map(status=>rows.filter(r=>r[0]===name&&r[3]===status).length)]);
console.log({totals,distribution});
assert.equal(new Set(rows.map(r=>r[0]+'/'+r[2])).size,rows.length);
const wb=Workbook.create({defaultFont:'Helvetica Neue'});
const s=wb.worksheets.add('Feature checklist');
const rg=a=>s.getRange(a);
s.showGridLines=false;
const font=(color='#212127',bold=false,size=10)=>({name:'Helvetica Neue',size,bold,color});
const all=rg('B2:F'+last);
all.format.font=font();
all.format.verticalAlignment='center';
rg('A1:A'+last).format.columnWidth=2;
for (const [k,px] of Object.entries({B:157,C:166,D:353,E:98,F:520})) rg(k+'1:'+k+last).format.columnWidthPx=px;
rg('A1:F1').format.rowHeight=9;
rg('B2:F2').values=[['Cerbyl B2B','Features','Implemented','Open','Local implementation review  ·  25 Dec 2026']];
rg('B3').values=[[s.name]];
rg('F3').values=[['Yes means available as described. No means missing or incomplete.']];
const fn=['=COUNTIF($D$6:$D$'+last+',"<>")',...['Yes','No'].map(v=>'=COUNTIFS($D$6:$D$'+last+',"<>",$E$6:$E$'+last+',"'+v+'")')];
rg('C3:E3').formulas=[fn];
rg('B2:F2').format.rowHeight=25;
rg('B3:F3').format.rowHeight=24;
rg('B4:F4').format.rowHeight=7;
rg('C2:E3').format.horizontalAlignment='center';
rg('B2').format.font=font('#161613',true,15);
rg('B3').format.font=font('#6E5126',true,11);
rg('C2:E2').format.font=font('#584A36',true,10);
rg('C3').format.font=font('#25251E',true,13);
rg('D3').format.font=font('#166140',true,13);
rg('E3').format.font=font('#993F26',true,13);
rg('F2').format.font=font('#3B3731',true,10);
rg('F3').format.font=font('#4F4D49',false,10);
rg('B2:F2').format.borders={bottom:{style:'thin',color:'#DFC995'}};
const headers=['Role','Area','Feature','Done?','What works or what’s missing'];
rg('B5:F'+last).values=[headers,...rows];
const table=s.tables.add('B5:F'+last,true,'CerbylB2BFeatures');
table.style='TableStyleLight1';
table.showFilterButton=true;
table.showBandedRows=false;
table.showBandedColumns=false;
const head=rg('B5:F5');
head.format.fill='#22201E';
head.format.font=font('#F3D39B',true,10.5);
head.format.rowHeight=26;
head.format.horizontalAlignment='left';
head.format.verticalAlignment='center';
rg('E5').format.horizontalAlignment='center';
const body=rg('B6:F'+last);
body.format.wrapText=true;
body.format.verticalAlignment='center';
body.format.rowHeight=35;
body.format.fill='#FFFFFF';
body.format.font=font();
body.format.borders={insideHorizontal:{style:'thin',color:'#E8E5DF'}};
rg('B6:B'+last).format.font=font('#302819',true);
rg('B6:B'+last).format.fill='#FBF7EF';
rg('C6:C'+last).format.font=font('#635033');
rg('D6:D'+last).format.font=font('#1B2024',true);
rg('F6:F'+last).format.font=font('#373D40');
for(let i=1;i<rows.length;i++) if(rows[i][0]!==rows[i-1][0]){
  const n=first+i;
  rg('B'+n+':F'+n).format.borders={top:{style:'thin',color:'#B79B6F'}};
}
const status=rg('E6:E'+last);
status.format.horizontalAlignment='center';
status.format.font=font('#20232B',true);
status.dataValidation={rule:{type:'list',values:['Yes','No']}};
for (const [value,fill,color] of [['Yes','#E3F4EB','#13563D'],['No','#FCE8E1','#992F1E']]){
  status.conditionalFormats.addCustom('=AND(LEN(TRIM($D6))>0,$E6="'+value+'")',{fill,font:{color,bold:true}});
}
s.freezePanes.freezeRows(5);
for(const [n,source] of refs) {
  const address='F'+n;
  wb.notes.add({id:s.name+':'+address,target:{cell:{sheetName:s.name,sheetId:s.sheetId,address}},authorId:'',createdAt:'',body:{plainText:source}});
}
wb.recalculate();
console.log('Summary before export',rg('C3:E3').values);
await fs.mkdir(out,{recursive:true});
await (await SpreadsheetFile.exportXlsx(wb)).save(output);
await fs.rename(output+'.inspect.ndjson',path.join(here,'check.ndjson')).catch(e=>{if(e.code!=='ENOENT')throw e});
const check=await SpreadsheetFile.importXlsx(await FileBlob.load(output));
const sh=check.worksheets.getItemAt(0);
assert.equal(sh.name,s.name);
assert.equal(check.worksheets.items.length,1);
assert.deepEqual(sh.getRange('B5:F'+last).values,[headers,...rows]);
console.log('Saved counts',sh.getRange('C3:E3').values,'notes',check.notes.items?.length, 'formulas',sh.getRange('C3:E3').formulas);
console.log((await check.inspect({kind:'table',sheetId:sh.name,range:'B5:F9',include:'values,formulas',maxChars:360,tableMaxRows:4,tableMaxCols:5})).ndjson);
console.log((await check.inspect({kind:'match',searchTerm:'#REF!|#DIV/0!|#VALUE!|#NAME[?]|#N/A|#NUM!|#NULL!|#SPILL!|#CALC!',options:{useRegex:true,maxResults:20},summary:'Formula error scan',maxChars:300})).ndjson);
async function render(file,range){
  const img=await check.render({sheetName:sh.name,range,scale:1,format:'png'});
  await fs.writeFile(path.join(here,file+'.png'),new Uint8Array(await img.arrayBuffer()));
}
await render('top','A1:F18');
await render('middle','A'+(rows.findIndex(r=>r[1]==='Classes')+5)+':F'+(rows.findIndex(r=>r[1]==='Classes')+17));
await render('bottom','A'+(last-14)+':F'+last);
await render('tools','A'+(rows.findIndex(r=>r[1]==='Tools · Study')+4)+':F'+(rows.findIndex(r=>r[1]==='Tools · Study')+14));
assert.deepEqual(sh.getRange('C3:E3').values[0],totals);
assert.equal(sh.tables.items.length,1);
const edit=sh.getRange('E6');
assert.equal(edit.values[0][0],'No');
edit.values=[['Yes']];
check.recalculate();
assert.deepEqual(sh.getRange('C3:E3').values[0],[totals[0],totals[1]+1,totals[2]-1]);
console.log('Saved data, original totals and an in-memory status change passed. Source notes:',refs.length);

