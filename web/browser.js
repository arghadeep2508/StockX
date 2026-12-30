'use strict';
// Online only: runs StockX's own Python code in this browser, so no server has to stay awake.
(() => {
  const KEY = 'stockx-desk';
  const main = document.getElementById('main');
  const show = (title, text, again) => {
    main.innerHTML = `<div class="load"><img src="logo-eagle.png" alt=""><h1>${title}</h1><p class="mute big">${text}</p>${again ? '<button class="btn pri" id="again">Try again</button>' : '<div class="meter" role="progressbar" aria-label="Loading"><i></i></div>'}</div>`;
    if (again) document.getElementById('again').onclick = () => location.reload();
  };
  show('Getting StockX ready', 'It runs right here in your browser. The first visit takes a few seconds.');

  let saved = '';
  try { saved = localStorage.getItem(KEY) || ''; } catch { /* private browsing: nothing is kept */ }

  const waiting = new Map();
  let n = 0, broken = '';
  const fail = (why) => {
    if (broken) return;
    broken = 'StockX stopped working in this tab. Reload the page to carry on.';
    console.error(why);
    for (const w of waiting.values()) w.reject(new Error(broken));
    waiting.clear();
    if (main.querySelector('.load')) show('StockX could not load', 'Check your internet and try again. It needs an up to date Chrome, Edge, Firefox or Safari.', true);
  };
  const worker = new Worker('worker.js', { type: 'module' });
  worker.onerror = (e) => fail(e.message || 'worker');
  worker.onmessage = ({ data: m }) => {
    if (m.failed) return fail(m.failed);
    if (m.save !== undefined) { try { localStorage.setItem(KEY, m.save); } catch { /* full or blocked */ } return; }
    const w = waiting.get(m.id);
    waiting.delete(m.id);
    if (m.status === 200) w?.resolve(m.answer); else w?.reject(new Error(m.answer.error));
  };
  worker.postMessage({ saved });
  window.stockxInBrowser = (path, body) => new Promise((resolve, reject) => {
    if (broken) return reject(new Error(broken));
    waiting.set(++n, { resolve, reject });
    worker.postMessage({ id: n, path, body: body ? JSON.stringify(body) : null });
  });
})();
