const { test, expect } = require('@playwright/test');
const fs = require('node:fs');
const path = require('node:path');

const base = process.env.CERBYL_PILOT_URL;
const credentialsPath = process.env.CERBYL_PILOT_CREDENTIALS;
const credentials = credentialsPath && fs.existsSync(credentialsPath) ? JSON.parse(fs.readFileSync(credentialsPath)) : [];
test.skip(!base || !credentials.length, 'Set CERBYL_PILOT_URL and CERBYL_PILOT_CREDENTIALS for the isolated browser demo.');

async function signIn(page, user) {
  await page.getByLabel('Username', { exact: true }).fill(user.username);
  await page.getByLabel('Password', { exact: true }).fill(user.password);
  await page.locator('button[type=submit]').first().click();
}

test('teacher launches a batch, students use mobile feedback and retry, and report preserves first attempts', async ({ browser }, testInfo) => {
  test.setTimeout(120000);
  const teacherContext = await browser.newContext({ viewport: { width: 1440, height: 980 } });
  const studentContext = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  const otherContext = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const teacher = await teacherContext.newPage();
  const student = await studentContext.newPage();
  const other = await otherContext.newPage();
  const errors = [];
  [teacher, student, other].forEach(page => page.on('pageerror', error => errors.push(error.message)));
  const capture = async (page, name) => {
    const file = testInfo.outputPath(`${name}.png`);
    await page.screenshot({ path: file });
    if (process.env.CERBYL_PILOT_SCREENSHOTS) {
      fs.mkdirSync(process.env.CERBYL_PILOT_SCREENSHOTS, { recursive: true });
      fs.copyFileSync(file, path.join(process.env.CERBYL_PILOT_SCREENSHOTS, `${name}.png`));
    }
  };
  const code = `CP${Date.now().toString(36).toUpperCase()}`;
  const batch = 'Saturday Mathematics';
  const title = 'Count all equally likely outcomes';
  const resource = 'Probability Worked Example';
  const invitee = credentials.find(user => user.role === 'invitee');
  const peer = credentials.find(user => user.username === 'northstar.student');

  await teacher.goto(`${base}/login`);
  await signIn(teacher, credentials.find(user => user.username === 'northstar.teacher'));
  await teacher.waitForURL('**/educator');
  await teacher.getByRole('link', { name: 'Set up a batch', exact: true }).click();
  await teacher.getByLabel('Course title', { exact: true }).fill('Coaching mathematics');
  await teacher.getByLabel('Course code', { exact: true }).fill(code);
  await teacher.getByLabel('Batch name', { exact: true }).fill(batch);
  await capture(teacher, '01-create-batch');
  await teacher.getByRole('button', { name: 'Create batch', exact: true }).click();
  await teacher.getByLabel('Aarav Northstar', { exact: true }).check();
  await teacher.getByLabel('New student emails').fill(invitee.email);
  await teacher.getByRole('button', { name: 'Save students and continue' }).click();
  const invite = await teacher.getByLabel(invitee.email, { exact: true }).inputValue();

  await teacher.getByLabel('Resource type').selectOption('upload');
  await teacher.getByLabel('Resource title').fill(resource);
  await teacher.locator('input[type=file]').setInputFiles({
    name: 'worked-example.txt', mimeType: 'text/plain',
    buffer: Buffer.from('Worked example: there is one gold counter among four counters, so the probability is 1/4.'),
  });
  await teacher.getByRole('button', { name: 'Publish resource' }).click();
  await teacher.getByLabel('Chapter', { exact: true }).fill('Probability');
  await teacher.getByLabel('Assignment title').fill(title);
  await teacher.getByLabel('Question text').fill('What is the probability of one gold counter among four?');
  for (const [i, label] of ['A', 'B', 'C', 'D'].entries()) {
    await teacher.getByLabel(`Option ${label}`, { exact: true }).fill(['1/3', '1/4', '3/4', '1/2'][i]);
  }
  await teacher.getByLabel('Correct option').selectOption('1');
  await teacher.getByLabel('Explanation', { exact: true }).fill('The denominator counts all four counters, including the gold counter.');
  await teacher.getByLabel('Page or section in the resource').fill('Worked example, first paragraph');
  await teacher.getByLabel('Include an optional written reflection with AI feedback').check();
  await teacher.getByLabel('Written prompt').fill('Explain how you chose your denominator.');
  await teacher.getByLabel('Rubric for the AI estimate').fill('Count all four counters, including the gold counter.');
  await teacher.getByLabel('I reviewed the answer key, explanations and sources.').check();
  await teacher.getByRole('button', { name: 'Publish and assign' }).click();
  await expect(teacher.getByRole('heading', { name: 'Practice assigned' })).toBeVisible();
  await teacher.getByRole('link', { name: 'View batch report', exact: true }).last().click();
  await expect(teacher.getByText('0 of 1 submitted')).toBeVisible();
  const reportURL = teacher.url();

  await student.goto(invite);
  await student.getByRole('link', { name: 'Sign in to accept' }).click();
  await signIn(student, invitee);
  await student.getByRole('button', { name: 'Accept invitation', exact: true }).click();
  await student.waitForURL('**/student');
  await student.getByRole('link', { name: 'Start next task' }).click();
  await expect(student.getByRole('heading', { name: title })).toBeVisible();
  await student.getByRole('radio', { name: '1/3', exact: true }).check();
  await student.getByLabel('How sure are you?').selectOption('3');
  await student.getByLabel(/Optional written reflection/).fill('I divided by three because three of the counters are blue.');
  await student.getByRole('button', { name: 'Submit practice' }).click();
  await expect(student.getByText('0 of 1 correct · 0%')).toBeVisible();
  await expect(student.getByRole('region', { name: 'Review mistakes' }).getByText('Worked example, first paragraph', { exact: true })).toBeVisible();
  const downloaded = student.waitForEvent('download');
  await student.getByRole('button', { name: `Download ${resource}` }).click();
  expect((await downloaded).suggestedFilename()).toBe('worked-example.txt');
  await student.getByRole('button', { name: 'Retry missed questions', exact: true }).scrollIntoViewIfNeeded();
  await capture(student, '02-mobile-source-review');
  await student.getByRole('button', { name: 'Retry missed questions', exact: true }).click();
  await student.getByRole('radio', { name: '1/4', exact: true }).check();
  await student.getByRole('button', { name: 'Submit retry' }).click();
  await expect(student.getByRole('status').filter({ hasText: '1 of 1 missed questions corrected' })).toBeVisible();
  await expect(student.getByText('0 of 1 correct · 0%')).toBeVisible();
  await capture(student, '03-mobile-retry-complete');
  expect(await student.locator('body').evaluate(body => body.scrollWidth <= innerWidth + 1)).toBe(true);
  await student.reload();
  await expect(student.getByText('Retry complete', { exact: false })).toBeVisible();

  await other.goto(`${base}/login`);
  await signIn(other, peer);
  await other.waitForURL('**/student');
  await other.goto(`${base}/student/learning`);
  await other.getByRole('button', { name: `Start practice: ${title}` }).click();
  await other.getByRole('radio', { name: '1/3', exact: true }).check();
  await other.getByLabel('How sure are you?').selectOption('2');
  await other.getByRole('button', { name: 'Submit practice' }).click();
  await expect(other.getByText('0 of 1 correct · 0%')).toBeVisible();

  await teacher.goto(reportURL);
  await expect(teacher.getByText('2 of 2 submitted')).toBeVisible();
  await expect(teacher.getByText('First-attempt accuracy · 0%')).toBeVisible();
  await expect(teacher.getByText('1 student retried · 1 of 1 missed answers corrected')).toBeVisible();
  await expect(teacher.getByText('Prioritize reteaching')).toBeVisible();
  await expect(teacher.getByText('1/3 · 2 students')).toBeVisible();
  await expect(teacher.getByRole('heading', { name: 'AI estimates for written reflections' })).toBeVisible();
  await expect(teacher.getByText('0 of 1 written responses estimated')).toBeVisible();
  await capture(teacher, '04-batch-report');
  expect(errors).toEqual([]);
  await Promise.all([teacherContext.close(), studentContext.close(), otherContext.close()]);
});
