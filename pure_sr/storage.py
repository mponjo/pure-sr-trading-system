"""SQLite storage. Needed so a signal can never be executed twice, even after a restart,
and to keep signals, orders and backtest reports. Holds no credentials."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

_SCHEMA = """
CREATE TABLE IF NOT EXISTS executions(key TEXT PRIMARY KEY, created REAL, account INTEGER, symbol TEXT, side TEXT,
  status TEXT, lots REAL, price REAL, sl REAL, tp REAL, ticket INTEGER, message TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS signals(id TEXT PRIMARY KEY, created REAL, body TEXT);
CREATE TABLE IF NOT EXISTS alerts(id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, level TEXT, stage INTEGER,
  symbol TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, kind TEXT, title TEXT, body TEXT);
CREATE TABLE IF NOT EXISTS oos(id INTEGER PRIMARY KEY AUTOINCREMENT, created REAL, dataset TEXT, params TEXT);
"""


class Storage:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript("PRAGMA journal_mode=WAL; PRAGMA synchronous=FULL;" + _SCHEMA)

    def _run(self, sql, args=()):
        with self._lock, self._db:
            return self._db.execute(sql, args)

    def _all(self, sql, args=()):
        with self._lock:
            return [dict(r) for r in self._db.execute(sql, args)]

    # The primary key is the execution lock: only one caller can ever insert a key.
    def reserve(self, key, account, symbol, side, lots, price, sl, tp) -> bool:
        return self._run("INSERT OR IGNORE INTO executions VALUES(?,?,?,?,?,'SENDING',?,?,?,?,NULL,'','')",
                         (key, time.time(), account, symbol, side, lots, price, sl, tp)).rowcount == 1

    def is_reserved(self, key) -> bool:
        return bool(self._all("SELECT 1 FROM executions WHERE key=?", (key,)))

    def finish(self, key, status, ticket=None, price=None, message="", detail=""):
        self._run("UPDATE executions SET status=?,ticket=?,price=COALESCE(?,price),message=?,detail=? WHERE key=?",
                  (status, ticket, price, message, detail, key))

    def executions(self, n=100):
        return self._all("SELECT * FROM executions ORDER BY created DESC LIMIT ?", (n,))

    def save_signal(self, sid, body) -> bool:
        return self._run("INSERT OR IGNORE INTO signals VALUES(?,?,?)", (sid, time.time(), json.dumps(body))).rowcount == 1

    def signals(self, n=50):
        return [json.loads(r["body"]) for r in self._all("SELECT body FROM signals ORDER BY created DESC LIMIT ?", (n,))]

    def signal_count_since(self, t):
        return self._all("SELECT COUNT(*) n FROM signals WHERE created>=?", (t,))[0]["n"]

    def add_alert(self, level, stage, symbol, text):
        return self._run("INSERT INTO alerts(created,level,stage,symbol,text) VALUES(?,?,?,?,?)",
                         (time.time(), level, stage, symbol, text)).lastrowid

    def alerts(self, n=80):
        return self._all("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (n,))

    def save_run(self, kind, title, body) -> int:
        return self._run("INSERT INTO runs(created,kind,title,body) VALUES(?,?,?,?)",
                         (time.time(), kind, title, json.dumps(body))).lastrowid

    def runs(self, n=30):
        return self._all("SELECT id,created,kind,title FROM runs ORDER BY id DESC LIMIT ?", (n,))

    def run(self, rid):
        r = self._all("SELECT * FROM runs WHERE id=?", (rid,))
        return {**r[0], "body": json.loads(r[0]["body"])} if r else None

    def log_oos(self, dataset, params) -> int:
        """Record a look at the sealed test data; returns how many looks there have been."""
        self._run("INSERT INTO oos(created,dataset,params) VALUES(?,?,?)", (time.time(), dataset, params))
        return self._all("SELECT COUNT(*) n FROM oos WHERE dataset=?", (dataset,))[0]["n"]

    def close(self):
        with self._lock:
            self._db.close()
