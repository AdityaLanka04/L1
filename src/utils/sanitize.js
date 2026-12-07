import DOMPurify from 'dompurify';

export const sanitizeHtml = (html, { openLinksInNewTab = false } = {}) => {
  if (!html) return '';
  const cleaned = DOMPurify.sanitize(String(html), {
    USE_PROFILES: { html: true },
    FORBID_TAGS: ['script', 'style', 'iframe', 'object', 'embed', 'form', 'input', 'meta', 'base'],
    FORBID_ATTR: ['onerror', 'onload', 'onclick', 'onmouseover', 'onfocus', 'onblur',
                  'onchange', 'onsubmit', 'onkeydown', 'onkeyup', 'onkeypress'],
  });
  if (!openLinksInNewTab) return cleaned;
  // Set these after sanitizing: DOMPurify removes target by default. This also
  // handles bare/autolinked URLs and HTML anchors in saved conversations.
  const template = document.createElement('template');
  template.innerHTML = cleaned;
  template.content.querySelectorAll('a[href]').forEach((link) => {
    link.setAttribute('target', '_blank');
    link.setAttribute('rel', 'noopener noreferrer');
  });
  return template.innerHTML;
};

export const escapeHtml = (str) => {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
};

// Validate that a URL is http/https before using it in href attributes
export const sanitizeUrl = (url) => {
  if (!url || typeof url !== 'string') return '';
  try {
    const parsed = new URL(url);
    return ['http:', 'https:'].includes(parsed.protocol) ? url : '';
  } catch {
    return '';
  }
};

// Validate that a navigation path is a safe relative internal path
export const safeInternalPath = (path) => {
  if (!path || typeof path !== 'string') return null;
  if (!path.startsWith('/')) return null;
  // Block javascript: and protocol-relative URLs embedded in paths
  if (/^\/\/|javascript:/i.test(path)) return null;
  return path;
};
