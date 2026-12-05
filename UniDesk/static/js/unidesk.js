document.addEventListener('DOMContentLoaded', function () {
  if (window.lucide && typeof window.lucide.createIcons === 'function') {
    window.lucide.createIcons();
  }

  // Smooth scroll-reveal animation for cards marked .ud-reveal
  const revealEls = document.querySelectorAll('.ud-reveal');
  if (revealEls.length) {
    if ('IntersectionObserver' in window) {
      const observer = new IntersectionObserver(
        function (entries) {
          entries.forEach(function (entry) {
            if (entry.isIntersecting) {
              entry.target.classList.add('is-visible');
              observer.unobserve(entry.target);
            }
          });
        },
        { threshold: 0.08, rootMargin: '0px 0px -24px 0px' }
      );
      document.documentElement.classList.add('reveal-enabled');
      revealEls.forEach(function (el) {
        observer.observe(el);
      });
    } else {
      revealEls.forEach(function (el) {
        el.classList.add('is-visible');
      });
    }
  }
});

// Safe minimal formatting for AI chat responses (escapes HTML first, then formats headings, lists, bold, code & line breaks)
window.formatUniDeskText = function (rawText) {
  const div = document.createElement('div');
  div.textContent = rawText || '';
  const escaped = div.innerHTML;

  function formatInline(text) {
    return text
      .replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>')
      .replace(/`([^`]+)`/g, '<code class="px-1 rounded bg-light text-primary">$1</code>');
  }

  const lines = escaped.split('\n');
  const htmlParts = [];
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    const headingMatch = line.match(/^\s*#{1,4}\s+(.+)$/);
    const bulletMatch = line.match(/^\s*(?:\*|•|-)\s+(.+)$/);
    const numberedMatch = line.match(/^\s*(\d+\.)\s+(.+)$/);

    if (headingMatch) {
      htmlParts.push('<div class="fw-bold text-dark mt-2 mb-1">' + formatInline(headingMatch[1]) + '</div>');
    } else if (bulletMatch) {
      htmlParts.push('<div class="ps-2 mb-1">&bull; ' + formatInline(bulletMatch[1]) + '</div>');
    } else if (numberedMatch) {
      htmlParts.push('<div class="ps-2 mb-1"><strong>' + numberedMatch[1] + '</strong> ' + formatInline(numberedMatch[2]) + '</div>');
    } else if (line.trim() === '') {
      const prev = htmlParts[htmlParts.length - 1] || '';
      if (prev && !prev.endsWith('</div>') && !prev.endsWith('<br>')) {
        htmlParts.push('<br>');
      }
    } else {
      const prev = htmlParts[htmlParts.length - 1] || '';
      if (prev && !prev.endsWith('</div>') && !prev.endsWith('<br>')) {
        htmlParts.push('<br>');
      }
      htmlParts.push(formatInline(line));
    }
  }
  return htmlParts.join('');
};
