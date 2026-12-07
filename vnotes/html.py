"""HTML outputs: a single scrolling page, or a book-style reader with one chapter per screen.

Both are standalone files; images load from the images/ folder next to them.
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import markdown

BASE_CSS = """
:root{--bg:#fbfbfa;--panel:#f3f4f2;--fg:#1d2128;--muted:#5d6470;--line:#e3e5e8;--accent:#2b59c3;--soft:#eef2fb;--code:#eef0f2;--ok:#2f8a4e}
@media (prefers-color-scheme: dark){:root{--bg:#14171c;--panel:#191d23;--fg:#e3e6eb;--muted:#9aa2ae;--line:#2b3038;--accent:#8fb0ff;--soft:#1c2433;--code:#1f242c;--ok:#6cc58c;color-scheme:dark}}
*{box-sizing:border-box}
html,body{margin:0}
body{background:var(--bg);color:var(--fg);font:17px/1.65 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,system-ui,sans-serif}
.prose{max-width:760px}
.prose h1{font-size:2rem;line-height:1.2;margin:0 0 16px;text-wrap:balance}
.prose h2{font-size:1.4rem;line-height:1.3;margin:40px 0 8px;text-wrap:balance}
.prose h3{font-size:1.15rem;margin:32px 0 8px}
.prose h4{font-size:1rem;margin:24px 0 6px}
.prose p,.prose ul,.prose ol,.prose table,.prose pre,.prose blockquote{margin:0 0 14px}
.prose a{color:var(--accent);text-decoration:none} .prose a:hover{text-decoration:underline}
.prose img{display:block;max-width:100%;height:auto;margin:20px 0 6px;border:1px solid var(--line);border-radius:8px}
.prose em{color:inherit}
.prose p>img+em,.prose p>em:first-child:last-child{color:var(--muted);font-size:.9rem}
.prose table{border-collapse:collapse;display:block;overflow-x:auto;font-size:.95rem}
.prose th,.prose td{border:1px solid var(--line);padding:8px 12px;text-align:left;vertical-align:top}
.prose th{background:var(--soft)}
.prose code{background:var(--code);padding:1px 5px;border-radius:4px;font-size:.88em}
.prose pre{background:var(--code);padding:14px;border-radius:8px;overflow-x:auto} .prose pre code{padding:0;background:none}
.prose blockquote{margin-left:0;padding:10px 16px;background:var(--soft);border-radius:8px;border-left:3px solid var(--accent)}
.prose blockquote p{margin:0 0 6px}
.prose details{margin:4px 0 0;color:var(--muted)} .prose summary{cursor:pointer;color:var(--accent)}
.prose li{margin-bottom:4px}
"""


def _md(text: str, toc: bool = False) -> str:
    exts = ["tables", "fenced_code", "sane_lists"] + (["toc"] if toc else [])
    return markdown.markdown(text, extensions=exts, output_format="html")


def _doc(title: str, css: str, body: str) -> str:
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{html.escape(title)}</title><style>{css}</style></head><body>{body}</body></html>"
    )


# ---------- Single page ----------

def write_page(path: Path, title: str, full_md: str) -> None:
    css = BASE_CSS + "main{margin:0 auto;padding:48px 20px 96px}.prose h2{padding-top:24px;border-top:1px solid var(--line)}"
    path.write_text(_doc(title, css, f"<main class=\"prose\">{_md(full_md, toc=True)}</main>"))


# ---------- Book ----------

BOOK_CSS = """
.app{display:grid;grid-template-columns:300px minmax(0,1fr);min-height:100vh}
.side{position:sticky;top:0;height:100vh;overflow-y:auto;background:var(--panel);border-right:1px solid var(--line);padding:24px 16px}
.side .book-title{font-weight:650;line-height:1.3;margin:0 8px 4px}
.side .progress{color:var(--muted);font-size:.85rem;margin:0 8px 16px}
.bar{height:4px;background:var(--line);border-radius:2px;margin:0 8px 18px;overflow:hidden}
.bar span{display:block;height:100%;background:var(--ok);width:0;transition:width .3s}
.side ol{list-style:none;margin:0;padding:0}
.side li a{display:grid;grid-template-columns:22px 1fr auto;gap:6px;align-items:baseline;padding:7px 8px;border-radius:6px;color:var(--fg);text-decoration:none;font-size:.93rem;line-height:1.35}
.side li a:hover{background:var(--soft)}
.side li a[aria-current="page"]{background:var(--soft);color:var(--accent);font-weight:600}
.side .num{color:var(--muted);font-variant-numeric:tabular-nums;font-size:.85rem}
.side .ts{color:var(--muted);font-size:.78rem;font-variant-numeric:tabular-nums}
.side .tick{color:var(--ok);font-size:.8rem}
.side .sep{height:1px;background:var(--line);margin:10px 8px}
.content{padding:40px 48px 64px;min-width:0}
.eyebrow{color:var(--muted);font-size:.8rem;letter-spacing:.06em;text-transform:uppercase;margin:0 0 6px}
.page[hidden]{display:none}
.pager{display:flex;justify-content:space-between;gap:12px;max-width:760px;margin-top:48px;padding-top:20px;border-top:1px solid var(--line)}
.pager a{display:flex;flex-direction:column;gap:2px;max-width:48%;padding:10px 14px;border:1px solid var(--line);border-radius:8px;color:var(--fg);text-decoration:none}
.pager a:hover{border-color:var(--accent)}
.pager a small{color:var(--muted);font-size:.78rem}
.pager a.next{margin-left:auto;text-align:right}
.pager a[hidden]{display:none}
.chapter-list{list-style:none;padding:0}
.chapter-list li{margin:0}
.chapter-list a{display:flex;justify-content:space-between;gap:12px;padding:10px 0;border-bottom:1px solid var(--line);color:var(--fg)}
.chapter-list a:hover{color:var(--accent);text-decoration:none}
.chapter-list .ts{color:var(--muted);font-size:.85rem;font-variant-numeric:tabular-nums;white-space:nowrap}
.topbar{display:none}
.hint{color:var(--muted);font-size:.8rem;margin:16px 8px 0}
a:focus-visible,button:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:860px){
  .app{grid-template-columns:1fr}
  .side{position:fixed;inset:0 25% 0 0;z-index:20;transform:translateX(-105%);transition:transform .2s;box-shadow:0 0 40px rgba(0,0,0,.25)}
  .side.open{transform:none}
  .topbar{display:flex;align-items:center;gap:12px;position:sticky;top:0;z-index:10;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 16px}
  .topbar button{white-space:nowrap;flex:none;font:inherit;font-size:.9rem;padding:6px 12px;border:1px solid var(--line);border-radius:6px;background:var(--panel);color:var(--fg)}
  .topbar span{font-size:.9rem;color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
  .content{padding:24px 16px 48px}
  .hint{display:none}
}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
"""

BOOK_JS = """
(() => {
  const KEY = 'vnotes:' + __KEY__;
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
    document.querySelector('.progress').textContent = `${n} of ${chapterIds.length} __UNITS__ read`;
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
"""


def write_book(path: Path, title: str, parts: dict, chapters: list[dict], heads: list[str],
               unit: str = "Chapter") -> None:
    """`unit` names a page: "Chapter" in a video's notes, "Lesson" in a course book (where each
    entry's time is the lesson's length rather than where the chapter starts)."""
    from .util import fmt_ts

    total = len(chapters)
    # Sidebar
    nav = ['<ol>', '<li><a href="#start"><span class="num">·</span><span class="label">Overview</span><span></span></a></li>']
    for c in chapters:
        nav.append(
            f'<li><a href="#ch-{c["number"]}"><span class="num">{c["number"]}</span>'
            f'<span class="label">{html.escape(c["title"])}</span>'
            f'<span class="ts"><span class="tick"></span> {fmt_ts(c["start"])}</span></a></li>')
    extras = [("glossary", "Glossary", parts["glossary"]), ("review", "Review questions", parts["review"])]
    extras = [e for e in extras if e[2]]
    if extras:
        nav.append('</ol><div class="sep"></div><ol>')
        nav += [f'<li><a href="#{pid}"><span class="num">·</span><span class="label">{lbl}</span><span></span></a></li>'
                for pid, lbl, _ in extras]
    nav.append("</ol>")

    # Pages
    contents = "".join(
        f'<li><a href="#ch-{c["number"]}"><span>{c["number"]}. {html.escape(c["title"])}</span>'
        f'<span class="ts">{fmt_ts(c["start"])}</span></a></li>' for c in chapters)
    pages = [f'<article class="page prose" id="start">{_md(parts["front"])}'
             f'<h2>{unit}s</h2><ol class="chapter-list">{contents}</ol></article>']
    for c, head, body in zip(chapters, heads, parts["chapters"]):
        pages.append(
            f'<article class="page prose" id="ch-{c["number"]}" hidden>'
            f'<p class="eyebrow">{unit} {c["number"]} of {total}</p>'
            f'<h1>{html.escape(c["title"])}</h1>{_md(body)}</article>')
    for pid, lbl, body in extras:
        pages.append(f'<article class="page prose" id="{pid}" hidden><h1>{lbl}</h1>{_md(body)}</article>')

    body = f"""
<div class="topbar"><button type="button" aria-label="Show contents">☰ Contents</button><span></span></div>
<div class="app">
  <nav class="side" aria-label="{unit}s">
    <p class="book-title">{html.escape(title)}</p>
    <p class="progress"></p>
    <div class="bar"><span></span></div>
    {''.join(nav)}
    <p class="hint">Use ← and → to turn pages.</p>
  </nav>
  <main class="content">
    {''.join(pages)}
    <div class="pager">
      <a class="prev" href="#"><small>← Previous</small><span></span></a>
      <a class="next" href="#"><small>Next →</small><span></span></a>
    </div>
  </main>
</div>
<script>{BOOK_JS.replace('__KEY__', json.dumps(title)).replace('__UNITS__', unit.lower() + 's')}</script>"""
    path.write_text(_doc(title, BASE_CSS + BOOK_CSS, body))
