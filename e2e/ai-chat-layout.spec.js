import { test, expect } from '@playwright/test';

const baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://localhost:3000';
const prompt = 'How is k-means clustering relevant to NEET? Is this really part of my preparation?';
const answer = '## Preparing for NEET\n\nFocus your study on Physics, Chemistry, and Biology.\n\n'
  + Array.from({ length: 12 }, (_, i) => `### Study session ${i + 1}\n\nRead the chapter, solve practice questions, and review the mistakes that relate to this subject.\n\n`).join('')
  + '| Subject | Practice | Review |\n|---|---|---|\n| Physics | Work through numerical problems | Revisit incorrect answers |\n\nEnd of the response.';

async function openChat(page, { empty = false, keyboard = false, multiTurn = false } = {}) {
  await page.addInitScript(({ keyboard }) => {
    localStorage.setItem('token', `test.${btoa(JSON.stringify({ exp: 4102444800, sub: 'layout-test' }))}.test`);
    localStorage.setItem('username', 'layout-test');
    localStorage.setItem('userProfile', JSON.stringify({ first_name: 'Learner', username: 'layout-test' }));
    sessionStorage.setItem('safetyAccepted', 'true');
    if (keyboard) {
      const viewport = new EventTarget();
      Object.assign(viewport, { height: 420, offsetTop: 30, scale: 1 });
      Object.defineProperty(window, 'visualViewport', { value: viewport, configurable: true });
    }
  }, { keyboard });
  // Fixtures only: no requests reach the production API or an AI provider.
  await page.route('**/*', route => {
    const url = new URL(route.request().url());
    if (url.origin === new URL(baseURL).origin) return route.continue();
    let body = {};
    if (url.pathname.includes('get_chat_sessions')) body = { sessions: [{ id: 42, title: 'NEET preparation', updated_at: '2026-12-06T05:00:00Z' }] };
    else if (url.pathname.includes('get_chat_folders')) body = { folders: [] };
    else if (url.pathname.includes('get_chat_messages')) body = [
      { id: 1, type: 'user', content: prompt, timestamp: '2026-12-06T05:00:00Z' },
      { id: 2, type: 'ai', content: answer, timestamp: '2026-12-06T05:01:00Z' },
      ...(multiTurn ? [
        { id: 3, type: 'user', content: 'Give me a Biology revision plan.', timestamp: '2026-12-06T05:02:00Z' },
        { id: 4, type: 'ai', content: answer, timestamp: '2026-12-06T05:03:00Z' },
      ] : []),
    ];
    return route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(body) });
  });
  await page.goto(`${baseURL}/ai-chat${empty ? '' : '/42'}`);
  await expect(page.getByRole('textbox', { name: 'Message the AI tutor' })).toBeVisible();
  if (!empty) await expect(page.locator('.ac-message.user').first()).toContainText(prompt);
}

async function expectContainedComposer(page, bottom = null) {
  const bounds = await page.evaluate(() => {
    const composer = document.querySelector('.ac-main > .ac-input-wrapper').getBoundingClientRect();
    const messages = document.querySelector('.ac-messages').getBoundingClientRect();
    const send = document.querySelector('.ac-main > .ac-input-wrapper .ac-send-btn').getBoundingClientRect();
    return { composerTop: composer.top, composerBottom: composer.bottom, messagesBottom: messages.bottom,
      sendBottom: send.bottom, viewport: window.innerHeight, width: document.documentElement.clientWidth,
      scrollWidth: document.documentElement.scrollWidth };
  });
  expect(bounds.composerBottom).toBeLessThanOrEqual(bottom ?? bounds.viewport);
  expect(bounds.sendBottom).toBeLessThanOrEqual(bounds.composerBottom);
  expect(bounds.messagesBottom).toBeLessThanOrEqual(bounds.composerTop + 1);
  expect(bounds.scrollWidth).toBeLessThanOrEqual(bounds.width);
}

for (const [name, width, height] of [['desktop', 1440, 900], ['ipad-landscape', 1194, 734], ['tablet', 1024, 768], ['phone', 390, 844]]) {
  test(`${name}: long replies and multiline input stay inside the viewport`, async ({ page, browserName }) => {
    await page.setViewportSize({ width, height });
    await openChat(page);
    await expectContainedComposer(page);
    await page.getByRole('textbox', { name: 'Message the AI tutor' }).fill('Help me make a plan.\nBiology first.\nThen Chemistry.\nThen Physics.');
    await expectContainedComposer(page);
    await page.locator('.ac-messages').evaluate(el => { el.scrollTop = 0; });
    await expect(page.locator('.ac-message.user .ac-message-content')).toHaveText(prompt);
    if (width <= 1100) {
      await expect(page.getByRole('complementary', { name: 'AI Chat navigation' })).not.toBeVisible();
      await page.getByRole('button', { name: 'Open AI Chat sidebar' }).click();
      await expect(page.getByRole('complementary', { name: 'AI Chat navigation' })).toBeVisible();
      await page.getByRole('complementary', { name: 'AI Chat navigation' }).getByRole('button', { name: 'Close AI Chat sidebar' }).click();
      await expectContainedComposer(page);
    }
    await page.getByRole('button', { name: 'Scroll to top', exact: true }).click();
    await expect(page.locator('.ac-message.user .ac-message-content')).toBeInViewport();
    await page.screenshot({ path: `artifacts/chat-layout/${browserName}-${name}.png` });
  });
}

test('Safari keyboard viewport keeps the composer visible and recovers when closed', async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await openChat(page, { keyboard: true });
  await page.getByRole('textbox', { name: 'Message the AI tutor' }).fill('A long draft while the keyboard is open.\n'.repeat(20));
  await expectContainedComposer(page, 450);
  await page.evaluate(() => {
    Object.assign(window.visualViewport, { height: 768, offsetTop: 0 });
    window.visualViewport.dispatchEvent(new Event('resize'));
  });
  await expectContainedComposer(page, 768);
});

test('empty chat remains usable on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openChat(page, { empty: true });
  await expect(page.getByRole('textbox', { name: 'Message the AI tutor' })).toBeInViewport();
});

for (const [width, height] of [[320, 568], [844, 390], [1024, 768], [1440, 900]]) {
  test(`conversation map and long draft at ${width}x${height}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await openChat(page, { multiTurn: true });
    await expect(page.getByRole('navigation', { name: 'Conversation map, 2 prompts' })).toBeVisible();
    await page.getByRole('textbox', { name: 'Message the AI tutor' }).fill('Biology revision notes and a long draft.\n'.repeat(30));
    await expectContainedComposer(page);
    const editor = page.getByRole('textbox', { name: 'Message the AI tutor' });
    expect(await editor.evaluate(el => el.scrollHeight > el.clientHeight)).toBe(true);
    await expect(page.getByRole('button', { name: 'Send message', exact: true })).toBeInViewport();
    await editor.fill('Keep my draft when I rotate the tablet.');
    await page.setViewportSize({ width: height, height: width });
    // WebKit dispatches visualViewport.resize after setViewportSize resolves.
    await expect.poll(() => page.locator('.ai-chat-page').evaluate(el => el.getBoundingClientRect().height)).toBe(width);
    await expectContainedComposer(page);
    await expect(editor).toHaveValue('Keep my draft when I rotate the tablet.');
  });
}

test('wide response table scrolls independently on a phone', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openChat(page);
  const table = page.locator('.ac-message-content table');
  await table.scrollIntoViewIfNeeded();
  const dimensions = await table.evaluate(el => {
    el.scrollLeft = el.scrollWidth;
    return { width: el.clientWidth, scrollWidth: el.scrollWidth, scrollLeft: el.scrollLeft };
  });
  expect(dimensions.scrollWidth).toBeGreaterThan(dimensions.width);
  expect(dimensions.scrollLeft).toBeGreaterThan(0);
  await expectContainedComposer(page);
});

test('desktop sidebar collapse preserves the draft and composer position', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await openChat(page, { multiTurn: true });
  const editor = page.getByRole('textbox', { name: 'Message the AI tutor' });
  await editor.fill('NEET preparation draft');
  await page.getByRole('button', { name: 'Close AI Chat sidebar', exact: true }).click();
  await expectContainedComposer(page);
  await expect(editor).toHaveValue('NEET preparation draft');
});
