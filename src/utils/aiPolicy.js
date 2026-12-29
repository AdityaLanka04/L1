// How each class AI policy reads to students and teachers. Cerbyl's personal AI Chat enforces it too.
const LABELS = {
  restricted: { short: 'No AI help', detail: 'Cerbyl AI Chat will not answer, solve or draft this work.' },
  guided: { short: 'AI hints only', detail: 'Cerbyl AI Chat coaches with hints but will not give answers or write it for you.' },
  open: { short: 'AI allowed', detail: 'You may use AI tools for this work.' },
};
export const aiPolicyLabel = policy => LABELS[policy] || { short: `AI ${policy || 'policy not set'}`, detail: '' };
