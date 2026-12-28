import DOMPurify from 'dompurify';

const BLOCK = /<\/(li|p|h[1-6]|div|tr)>|<br\s*\/?>/gi;

/** Terms as plain lines, in the order they were written: list items, paragraphs and headings alike. The PDFs print these lines and the
 * editor shows them. (Headings beside a list and items over two lines used to be left out, and "&" was printed as "&amp;".) */
export function parseTermsHtml(html) {
  let text = String(html || '');
  if (/<(li|p|h[1-6]|div|tr)\b/i.test(text)) text = text.replace(/\s*\n\s*/g, ' ');
  const clean = DOMPurify.sanitize(text.replace(BLOCK, '\n'));
  return (new window.DOMParser().parseFromString(clean, 'text/html').body.textContent || '').split('\n').map((l) => l.replace(/\s+/g, ' ').trim()).filter(Boolean);
}

export const termsToHtml = (lines) => `<ol>\n${lines.map((l) => `<li>${l.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')}</li>`).join('\n')}\n</ol>`;
