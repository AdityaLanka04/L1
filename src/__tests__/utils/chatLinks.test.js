import { marked } from 'marked';
import { sanitizeHtml } from '../../utils/sanitize';

describe('chat links', () => {
  it.each([
    '[Read this](https://docs.python.org/3/tutorial/)',
    'https://docs.python.org/3/tutorial/',
    '<a href="https://docs.python.org/3/tutorial/" target="_self">Read this</a>',
    '[Read this][1]\n\n[1]: https://docs.python.org/3/tutorial/',
  ])('opens rendered links in a new tab after sanitization: %s', (markdown) => {
    const container = document.createElement('div');
    container.innerHTML = sanitizeHtml(marked.parse(markdown), { openLinksInNewTab: true });
    const link = container.querySelector('a');
    expect(link.getAttribute('href')).toBe('https://docs.python.org/3/tutorial/');
    expect(link.getAttribute('target')).toBe('_blank');
    expect(link.getAttribute('rel')).toBe('noopener noreferrer');
  });

  it('continues removing unsafe links and event handlers', () => {
    const container = document.createElement('div');
    container.innerHTML = sanitizeHtml('<a href="javascript:alert(1)" onclick="alert(1)">bad</a>', { openLinksInNewTab: true });
    expect(container.querySelector('a').hasAttribute('href')).toBe(false);
    expect(container.querySelector('a').hasAttribute('onclick')).toBe(false);
  });
});
