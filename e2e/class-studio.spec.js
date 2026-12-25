const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

const base = process.env.CERBYL_PILOT_URL;
const credentialsPath = process.env.CERBYL_PILOT_CREDENTIALS;
const credentials = credentialsPath && fs.existsSync(credentialsPath) ? JSON.parse(fs.readFileSync(credentialsPath)) : [];
const live = process.env.CERBYL_STUDIO_AI === '1';
test.skip(!base || !credentials.length, 'Provide the isolated pilot URL and credentials file.');
test.use({ channel: 'chrome', actionTimeout: 12000 });
test.describe.configure({mode:'serial'});

async function open(browser, role) {
  const page = await browser.newPage({ viewport: {width:1440,height:900} });
  const user = credentials.find(row => row.username === 'northstar.' + role);
  page.on('pageerror', error => console.error(role, error.message.slice(0, 200)));
  await page.goto(base + '/login');
  await page.getByLabel('Username', {exact:true}).fill(user.username);
  await page.getByLabel('Password', {exact:true}).fill(user.password);
  await page.locator('button[type=submit]').first().click();
  await page.waitForURL('**' + user.portal);
  return page;
}

const capture = async (page, name) => {
  const dir = process.env.CERBYL_PILOT_SCREENSHOTS;
  for (const close of await page.getByRole('button',{name:'Dismiss notification'}).all()) {
    await close.click({timeout:600}).catch(() => {});
  }
  await page.waitForTimeout(350);
  if (dir) {
    fs.mkdirSync(dir, {recursive:true});
    await page.screenshot({path:path.join(dir, name + '.png')});
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
};

const button = (page, name) => page.getByRole('button', {name, exact:true});

test('private draft, explicit publishing, student study, private copy and class and centre evidence', async ({ browser }) => {
  test.setTimeout(190000);
  const t = await open(browser, 'teacher');
  const s = await open(browser, 'student');
  const name = 'Outcomes ' + Date.now().toString().slice(-6);
  await t.getByRole('link',{name:'Study assignments',exact:true}).first().click();
  await button(t, 'Upload resource').click();
  await t.locator('input[type=file]').setInputFiles({
    name: 'Goldenrod.txt', mimeType:'text/plain',
    buffer: Buffer.from('The Goldenrod experiment uses a bag with five red and two blue counters. There are seven equally likely outcomes. The chance of blue is 2/7. Red has probability 5/7. The code word for this class example is Marigold.'),
  });
  await t.getByLabel('Resource title').fill(name);
  await capture(t, '01-resource');
  await button(t,'Publish resource').click();
  await t.getByLabel('Format').waitFor();
  await capture(t, '02-create');
  if (live) {
    await button(t, 'Generate draft with AI').click();
    await t.getByLabel('Assignment title').waitFor({timeout:100000});
    await expect(t.getByRole('textbox', {name:'Notes',exact:true})).toHaveValue(/(two|2) blue|(five|5) red|2\s*\/\s*7|frac\{2\}\{7\}/i);
  } else {
    await button(t,'Write my own').click();
    await button(t,'Start draft').click();
    await t.getByLabel('Class resource').selectOption({label:name});
    await t.getByRole('textbox',{name:'Notes',exact:true}).fill('## Probability\nThe code word is Marigold. Five red and two blue counters give seven outcomes.');
  }
  await t.getByLabel('Assignment title').fill(name + ' reading');
  await capture(t,'03-draft');
  await button(t,'Review assignment').click();
  await t.getByText('Review before assigning').waitFor();
  await capture(t,'04-review');
  await s.goto(base + '/student/learning?section=1&view=Study');
  await s.getByText('Assigned quizzes appear', {exact:false}).waitFor();
  await expect(s.getByText(name + ' reading',{exact:true})).toHaveCount(0);
  await t.getByRole('checkbox').check();
  await button(t,'Assign to Evening cohort').click();
  await t.getByText('Assigned to Evening cohort.', {exact:false}).waitFor();
  await capture(t,'05-assigned');
  await s.goto(base + '/student/learning');
  await s.getByRole('heading',{name:name+' reading',exact:true}).waitFor();
  await capture(s,'06-plan');
  await s.getByRole('button',{name:new RegExp('Open study assignment.*'+name)}).click();
  await button(s,'Mark complete').waitFor();
  await capture(s,'07-reading');
  await button(s,'Mark complete').click();
  await s.getByText('Completed',{exact:true}).waitFor();
  await capture(s,'08-complete');
  const reading = s.url();
  await button(s,'Save a private copy').click();
  await s.waitForURL('**/notes/editor/*');
  await s.waitForTimeout(900);
  await capture(s,'09-copy');
  await t.getByRole('link',{name:'View class results'}).click();
  const assigned = t.locator('.b2b-pilot-completion').filter({hasText:name+' reading'});
  await assigned.getByText('Student progress').click();
  await expect(assigned).toContainText('Aarav');
  await assigned.scrollIntoViewIfNeeded();
  await capture(t,'10-results');
  const o = await open(browser,'owner');
  await button(o,'Centre report').click();
  await o.getByText('unique students',{exact:false}).waitFor();
  await capture(o,'11-centre');
  await o.getByRole('button',{name:'View results for Evening cohort'}).click();
  await expect(o.getByText(name+' reading',{exact:true})).toBeVisible();
  await s.goto(reading);
  await button(s,'Ask Course Tutor').click();
  await s.waitForURL('**/ai-chat/*');
  await s.getByLabel('Course context').locator('summary').click();
  await expect(s.getByLabel('Course context')).toContainText(name);
  await capture(s,'12-tutor');
  await s.reload();
  await expect(s.getByLabel('Course context')).toContainText('Evening cohort');
  if (live) {
    const input = s.locator('textarea:visible').last();
    await input.fill('What code word did the teacher include in the Goldenrod example? Give only the word.');
    await input.press('Enter');
    await expect(s.getByText(/Marigold/i).first()).toBeVisible({timeout:50000});
    await capture(s,'13-grounded-answer');
  }
  await Promise.all([t.close(),s.close(),o.close()]);
});

test('generated cards, learning path and quiz preserve class progress, scores and retries', async ({ browser }) => {
  test.skip(!live, 'Uses an AI-enabled test worker.');
  test.setTimeout(320000);
  const t = await open(browser, 'teacher');
  const s = await open(browser, 'student');
  const suffix = Date.now().toString().slice(-6);
  const resource = 'Colours ' + suffix;
  await t.goto(base + '/educator/learning?section=1&view=Study');
  await button(t, 'Upload resource').click();
  await t.locator('input[type=file]').setInputFiles({
    name: 'Colours.txt', mimeType:'text/plain',
    buffer: Buffer.from('Counting outcomes in simple probability. A bag contains five red counters, three yellow and two blue. Each is equally likely to be picked. The total is ten. Red has probability 1/2, yellow has probability 3/10 and blue has probability 1/5. For the probability of an event, divide the number of favourable outcomes by all possible outcomes. A green counter is impossible. Red or blue has probability 7/10. If a blue counter is removed, the bag has nine counters left including one blue.'),
  });
  await t.getByLabel('Resource title').fill(resource);
  await button(t,'Publish resource').click();
  await t.getByLabel('Format').waitFor();
  for (const kind of ['flashcards','path','quiz']) {
    const name = 'Counting outcomes · ' + kind + ' ' + suffix;
    await t.getByLabel('Published resource').selectOption({label:resource});
    await t.getByLabel('Format').selectOption(kind);
    await t.getByLabel('Chapter or topic').fill('Counting outcomes');
    await button(t,'Generate draft with AI').click();
    await expect(t.locator('.class-study').getByLabel('Assignment title').or(t.locator('.class-study [role=alert]'))).toBeVisible({timeout:90000});
    await expect(t.locator('.class-study [role=alert]')).toHaveCount(0);
    await t.getByLabel('Assignment title').fill(name);
    let answers = [];
    if (kind === 'quiz') {
      answers = await t.getByRole('combobox',{name:'Correct option',exact:true}).evaluateAll(nodes => nodes.map(n => Number(n.value)));
      expect(answers.length).toBeGreaterThan(0);
      expect(answers.every(Number.isInteger)).toBe(true);
    }
    await button(t,'Review assignment').click();
    await t.getByText('Review before assigning').waitFor();
    await capture(t,kind+'-review');
    await t.getByRole('checkbox').check();
    await button(t,'Assign to Evening cohort').click();
    await t.getByText('Assigned to Evening cohort.', {exact:false}).waitFor();
    await s.goto(base + '/student/learning?view=My+plan');
    const task = s.locator('.b2b-upcoming article, .b2b-priority-task').filter({hasText:name});
    await task.getByRole('button').click();
    await s.waitForURL(/view=(Study|Checkpoints)&item=\d+/);
    if (kind !== 'quiz') {
      for (let i=0;i<20;i++) {
        if (kind === 'flashcards') await button(s,'Show answer').click();
        const next = button(s,kind==='flashcards'?'Next card':'Complete step');
        const finish = button(s,'Mark complete');
        await next.or(finish).waitFor();
        if (!i) await capture(s,kind+'-start');
        if (await finish.isVisible()) { await finish.click(); break; }
        await next.click();
        await s.getByText(new RegExp('^'+(i+1)+' of [0-9]+ completed$')).waitFor();
        if (!i) await s.reload();
      }
      await s.locator('.class-study').getByText('Completed',{exact:true}).waitFor();
      await capture(s,kind+'-completed');
    } else {
      const quiz = s.locator('.b2b-practice-form').filter({hasText:name});
      await quiz.waitFor();
      await expect(s.locator('.b2b-practice-form')).toHaveCount(1);
      await capture(s,'quiz-before-submit');
      for(let i=0;i<answers.length;i++) {
        const row = quiz.locator('fieldset').nth(i);
        await row.getByRole('radio').nth(i ? answers[i] : answers[i] ? 0 : 1).check();
        await row.locator('select').selectOption('2');
      }
      await button(s,'Submit practice').click();
      await button(s,'Retry missed questions').waitFor();
      await capture(s,'quiz-first-attempt');
      const attempt = s.url();
      await s.goto(base + '/weaknesses');
      await s.locator('.wa-syllabus-queue').getByText(new RegExp('quiz '+suffix)).waitFor();
      await expect(s.getByText('No weak topics detected.')).toHaveCount(0);
      await capture(s,'quiz-weakness');
      await s.locator('.wa-syllabus-queue a').filter({hasText:name}).click();
      await s.waitForURL(attempt);
      await button(s,'Retry missed questions').click();
      await s.locator('.b2b-pilot-retry').getByRole('radio').nth(answers[0]).check();
      await button(s,'Submit retry').click();
      await s.getByText(/Retry complete/).waitFor();
      await capture(s,'quiz-retry');
      await s.goto(base + '/weaknesses');
      const updatedEvidence = s.waitForResponse(response =>
        response.url().endsWith('/institution/student/evidence') && response.ok());
      await s.getByRole('button',{name:'Refresh Priority diagnosis'}).click();
      const evidence = await (await updatedEvidence).json();
      expect(evidence.weak.some(row => row.title === name)).toBe(false);
      await expect(s.locator('.wa-syllabus-queue a').filter({hasText:name})).toHaveCount(0);
      await capture(s,'quiz-weakness-after-retry');
      await s.goto(base + '/analytics');
      await expect(s.locator('.an-class-work')).toContainText('corrected on retry');
      await s.locator('.an-class-work').scrollIntoViewIfNeeded();
      await capture(s,'quiz-analytics');
      await s.goto(base + '/activity-timeline');
      await expect(s.getByText(name,{exact:true}).first()).toBeVisible();
      await s.getByText(name,{exact:true}).first().scrollIntoViewIfNeeded();
      await capture(s,'quiz-timeline');
    }
  }
  await t.getByRole('link',{name:'View class results'}).click();
  await t.locator('.b2b-pilot-completion').filter({hasText:'quiz '+suffix}).getByText('Student scores').click();
  await capture(t,'quiz-class-report');
  await t.close();
  await s.close();
});

test('personal tools support people lookup, XP, search and a private slide review copy', async ({browser}) => {
  test.setTimeout(120000);
  const s = await open(browser, 'student');
  await s.getByRole('link', {name:'All tools',exact:true}).or(button(s,'All tools')).first().click();
  const hub = s.locator('.institution-tools');
  await expect(hub.locator('a')).toHaveCount(28);
  await hub.getByRole('searchbox').fill('social');
  await expect(hub.locator('a')).toHaveCount(1);
  await hub.getByRole('link',{name:'Social Hub'}).click();
  await s.getByRole('link',{name:/Friends & Requests/i}).click();
  await button(s,'Find people').first().click();
  await s.getByLabel('Search learners by username or email').fill('northstar.student2');
  await expect(s.locator('.fd-users-list')).toContainText(/Riya|northstar.student2/i);
  await capture(s,'social-lookup');
  await s.goto(base+'/xp-roadmap');
  await s.getByLabel('Level summary').waitFor();
  await s.locator('.pnw-identity-actions .pnw-primary-action').click();
  await expect(s.getByRole('dialog').or(s.locator('.an-class-work'))).toBeVisible();
  await capture(s,'xp-action');
  await s.goto(base+'/search-hub');
  const search = s.getByPlaceholder('Ask me anything... or type /help');
  await search.fill('/progress');
  await s.getByRole('button',{name:'Search',exact:true}).click();
  await s.waitForURL('**/study-insights', {timeout:35000});
  await s.waitForTimeout(1200);
  await capture(s,'search-progress');
  const t = await open(browser, 'teacher');
  const page = await browser.newPage();
  await page.setContent('<h1>Equally likely outcomes</h1><p>In this experiment three of the ten counters are yellow. The probability of yellow is 3/10.</p>');
  const pdf = await page.pdf();
  await page.close();
  const title = 'Counters' + Date.now().toString().slice(-6);
  await t.goto(base + '/slide-explorer');
  await button(t,'Upload Slides').first().click();
  await t.getByLabel('Choose presentations').setInputFiles({name:title+'.pdf', mimeType:'application/pdf', buffer:pdf});
  await t.getByText(title,{exact:true}).first().waitFor();
  await capture(t, 'slides-upload');
  await t.goto(base+'/educator/learning?section=1&view=Study');
  await button(t, 'My library').click();
  await t.getByRole('combobox', {name:'Personal item'}).selectOption({label:title+'.pdf'});
  await button(t,'Open review copy').click();
  await expect(t.getByRole('textbox',{name:'Notes',exact:true})).toHaveValue(/3\s*\/\s*10/);
  await button(t,'Review assignment').click();
  await expect(t.locator('.class-study-preview')).toContainText('yellow');
  await capture(t,'slides-review-copy');
  await s.goto(base+'/student/learning?section=1&view=Study');
  await s.getByText('Assigned quizzes appear', {exact:false}).waitFor();
  await expect(s.locator('.class-study')).not.toContainText(title);
  await Promise.all([t.close(),s.close()]);
});
