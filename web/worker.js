// Runs Python (Pyodide) away from the page, so a long backtest never freezes the screen.
import { loadPyodide } from './pyodide/pyodide.mjs';

const START = `
import json, sys
sys.path.insert(0, "/home/pyodide")
from urllib.parse import parse_qsl, urlsplit
from stockx.app import App

class BrowserStore:
    def __init__(self, text):
        self.text = text
    def load(self):
        return json.loads(self.text) if self.text else {}
    def save(self, data):
        self.text = json.dumps(data)

store = BrowserStore(saved)
try:
    app = App(store=store)
except Exception as e:  # saved by an older version, or damaged
    print("Starting afresh:", type(e).__name__, e)
    store = BrowserStore("")
    app = App(store=store)

def answer(path, body):
    url = urlsplit(path)
    status, out = app.answer(url.path, dict(parse_qsl(url.query)), None if body is None else json.loads(body))
    return json.dumps([status, out, store.text])
`;
const ready = new Promise((resolve, reject) => {
  self.start = async (saved) => {
    try {
      const [py, zip] = await Promise.all([loadPyodide({ indexURL: new URL('./pyodide/', import.meta.url).href }), fetch('./code.zip').then((r) => { if (!r.ok) throw new Error('code.zip ' + r.status); return r.arrayBuffer(); })]);
      py.unpackArchive(zip, 'zip');
      py.globals.set('saved', saved);
      py.runPython(START);
      resolve(py.globals.get('answer'));
    } catch (e) { reject(e); self.postMessage({ failed: String(e) }); }
  };
});
ready.catch(() => {});
let last = '';
self.onmessage = async ({ data: m }) => {
  if (m.saved !== undefined) return self.start(m.saved);
  try {
    const [status, answer, text] = JSON.parse((await ready)(m.path, m.body ?? undefined));
    if (text !== last) self.postMessage({ save: last = text });
    self.postMessage({ id: m.id, status, answer });
  } catch (e) { self.postMessage({ failed: String(e) }); }
};
// A failed download inside Pyodide surfaces only here.
self.addEventListener('unhandledrejection', (e) => self.postMessage({ failed: String(e.reason) }));
