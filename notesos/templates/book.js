(() => {
  const KEY = 'notesos:' + {{ title|tojson }};
  const pages = [...document.querySelectorAll('.page')];
  const ids = pages.map(p => p.id);
  const links = [...document.querySelectorAll('.side li a')];
  const chapterIds = ids.filter(id => id.startsWith('ch-'));
  const side = document.querySelector('.side');
  const prev = document.querySelector('.pager .prev');
  const next = document.querySelector('.pager .next');
  const here = document.querySelector('.topbar span');
  let state = {};
  try { state = JSON.parse(localStorage.getItem(KEY)) || {}; } catch (e) {}
  state.read = state.read || [];
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(state)); } catch (e) {} };
  const label = id => document.querySelector(`.side a[href="#${id}"] .label`).textContent;

  function show(id) {
    if (!ids.includes(id)) id = 'start';
    pages.forEach(p => { p.hidden = p.id !== id; });
    links.forEach(a => a.getAttribute('href') === '#' + id ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
    const i = ids.indexOf(id);
    for (const [el, j] of [[prev, i - 1], [next, i + 1]]) {
      el.hidden = j < 0 || j >= ids.length;
      if (!el.hidden) { el.href = '#' + ids[j]; el.querySelector('span').textContent = label(ids[j]); }
    }
    if (id.startsWith('ch-') && !state.read.includes(id)) state.read.push(id);
    state.last = id; save();
    const n = chapterIds.filter(c => state.read.includes(c)).length;
    document.querySelector('.progress').textContent = `${n} of ${chapterIds.length} {{ unit|lower }}s read`;
    document.querySelector('.bar span').style.width = (100 * n / chapterIds.length) + '%';
    links.forEach(a => { const t = a.querySelector('.tick'); if (t) t.textContent = state.read.includes(a.getAttribute('href').slice(1)) ? '✓' : ''; });
    here.textContent = label(id);
    side.classList.remove('open');
    requestAnimationFrame(() => window.scrollTo(0, 0));
  }
  if ('scrollRestoration' in history) history.scrollRestoration = 'manual';

  window.addEventListener('hashchange', () => show(location.hash.slice(1)));
  document.addEventListener('keydown', e => {
    if (e.metaKey || e.ctrlKey || e.altKey || /input|textarea/i.test(e.target.tagName)) return;
    if (e.key === 'ArrowRight' && !next.hidden) location.hash = next.getAttribute('href');
    if (e.key === 'ArrowLeft' && !prev.hidden) location.hash = prev.getAttribute('href');
  });
  document.querySelector('.topbar button').addEventListener('click', () => side.classList.toggle('open'));
  show(location.hash.slice(1) || state.last || 'start');
})();
