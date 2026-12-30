"""Saved data. A file on your own computer, or memory only for the public demo."""
import json
import os
from pathlib import Path


class MemoryStore:
    def __init__(self):
        self._text = None

    def load(self):
        return json.loads(self._text) if self._text else {}

    def save(self, data):
        self._text = json.dumps(data)


class FileStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        if not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except ValueError:
            # Keep the damaged file so nothing is lost, and start clean.
            os.replace(self.path, self.path.with_suffix(".damaged.json"))
            return {}

    def save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)
