"""Keeps the café's history safe across restarts: books, reports, stock, footfall, learned pairings, decisions.

Every part of the system keeps writing its own file in data/ as before (that is the local fallback and what the
owner opens on a PC). This module mirrors those files into a database:
  * on server start, BEFORE the other modules read them, every file stored in the database is written back to
    data/ (a hosted server like Render's free plan starts each time on a fresh, empty disk);
  * while the server runs, a changed file is uploaded within SAVE_EVERY_S seconds, and at once when a day closes
    and when the server shuts down.

Database, by env:
  DATABASE_URL          postgres://user:pass@host:port/db   (Render Postgres, Supabase, Neon... any Postgres)
  CAFE_PERSIST_SQLITE   a path to a SQLite file              (a local fallback / tests)
Without either, nothing changes: the files in data/ are the only copy (fine on a PC, lost on Render).
"""
import atexit
import hashlib
import os
import sqlite3
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

DATA = Path(__file__).resolve().parents[1] / "data"
SAVE_EVERY_S = float(os.getenv("CAFE_PERSIST_EVERY_S", "30"))
MAX_BYTES = 8 * 1024 * 1024          # one file; larger ones (should never happen) are skipped, never block


def files():
    """key -> path of every file that is the café's history (same env overrides the modules use)."""
    env = lambda k, d: Path(os.getenv(k) or d)
    out = {
        "ledger.json": env("CAFE_LEDGER", DATA / "ledger.json"),
        "reports.xlsx": env("CAFE_REPORTS_XLSX", DATA / "reports.xlsx"),
        "stock_state.json": env("CAFE_STOCK_STATE", DATA / "stock_state.json"),
        "stock_state_orders.json": env("CAFE_STOCK_STATE", DATA / "stock_state.json").with_name(
            env("CAFE_STOCK_STATE", DATA / "stock_state.json").stem + "_orders.json"),
        "footfall.jsonl": env("CAFE_FOOTFALL_LOG", DATA / "footfall.jsonl"),
        "sim_calendar.json": env("CAFE_SIM_CALENDAR", DATA / "sim_calendar.json"),
        "order_pairings.json": env("CAFE_PAIRINGS", DATA / "order_pairings.json"),
        "decision_log.jsonl": env("CAFE_DECISION_LOG", DATA / "decision_log.jsonl"),
        "loyalty.json": env("CAFE_LOYALTY", DATA / "loyalty.json"),
    }
    rep = env("CAFE_REPORTS_DIR", DATA / "reports")          # the agent's written reports (md/json)
    if rep.is_dir():
        for p in sorted(rep.iterdir()):
            if p.is_file() and p.suffix in (".md", ".json"):
                out[f"reports/{p.name}"] = p
    return out


def report_path(key):
    return Path(os.getenv("CAFE_REPORTS_DIR") or DATA / "reports") / key.split("/", 1)[1]


class Store:
    """A tiny key -> bytes table, in Postgres or SQLite."""

    def __init__(self):
        self.kind, self.error, self.where = "", "", ""
        self.lock = threading.Lock()
        url = os.getenv("DATABASE_URL", "").strip()
        lite = os.getenv("CAFE_PERSIST_SQLITE", "").strip()
        if url.startswith(("postgres://", "postgresql://")):
            self.kind, self.url = "postgres", url
            u = urlparse(url)
            self.where = f"Postgres {u.hostname}"
        elif lite:
            self.kind, self.path = "sqlite", lite
            self.where = f"SQLite {lite}"
        self.conn = None

    @property
    def on(self):
        return bool(self.kind)

    def _connect(self):
        if self.conn is not None:
            return self.conn
        if self.kind == "sqlite":
            self.conn = sqlite3.connect(self.path, check_same_thread=False)
            self.conn.execute("CREATE TABLE IF NOT EXISTS cafe_files (key TEXT PRIMARY KEY, body BLOB, sha TEXT, updated REAL)")
            self.conn.commit()
            return self.conn
        import pg8000.native as pg   # pure Python driver (requirements.txt)
        import ssl
        u = urlparse(self.url)
        kw = dict(user=unquote(u.username or ""), password=unquote(u.password or ""), host=u.hostname,
                  port=u.port or 5432, database=(u.path or "/postgres").lstrip("/") or "postgres", timeout=15)
        # hosted databases want TLS from outside their network; inside it (Render "internal URL") plain works
        want_ssl = "sslmode=disable" not in (u.query or "") and "." in (u.hostname or "")
        try:
            self.conn = pg.Connection(**kw, ssl_context=ssl.create_default_context() if want_ssl else None)
        except Exception:
            if not want_ssl:
                raise
            self.conn = pg.Connection(**kw)          # a server without TLS
        self.conn.run("CREATE TABLE IF NOT EXISTS cafe_files (key TEXT PRIMARY KEY, body BYTEA, sha TEXT, updated DOUBLE PRECISION)")
        return self.conn

    def _run(self, sql, args=()):
        with self.lock:
            for attempt in (1, 2):                    # one reconnect: hosted databases drop idle connections
                try:
                    c = self._connect()
                    if self.kind == "sqlite":
                        cur = c.execute(sql.replace("%s", "?"), args)
                        rows = cur.fetchall()
                        c.commit()
                        return rows
                    names = {f"p{i}": v for i, v in enumerate(args)}
                    q, i = sql, 0
                    while "%s" in q:
                        q = q.replace("%s", f":p{i}", 1)
                        i += 1
                    return c.run(q, **names) or []
                except Exception as e:
                    self.error = str(e)[:200]
                    try:
                        self.conn and self.conn.close()
                    except Exception:
                        pass
                    self.conn = None
                    if attempt == 2:
                        raise

    def all(self):
        return {k: (bytes(b), s) for k, b, s in self._run("SELECT key, body, sha FROM cafe_files")}

    def put(self, key, body, sha):
        self._run("INSERT INTO cafe_files (key, body, sha, updated) VALUES (%s, %s, %s, %s) "
                  "ON CONFLICT (key) DO UPDATE SET body = EXCLUDED.body, sha = EXCLUDED.sha, updated = EXCLUDED.updated",
                  (key, body, sha, time.time()))


store = Store()
_saved: dict = {}          # key -> sha last stored
status = {"db": store.where or None, "restored": 0, "uploaded": 0, "last_save": None, "error": ""}


def _sha(b):
    return hashlib.sha1(b).hexdigest()


def restore():
    """Server start: the database is the truth for history. Call before any module reads data/."""
    if not store.on:
        return 0
    try:
        rows = store.all()
    except Exception as e:
        status["error"] = f"restore: {e}"[:200]
        print("persist: database not reachable, using local files:", e)
        return 0
    paths = files()
    n = 0
    for key, (body, sha) in rows.items():
        p = paths.get(key) or (report_path(key) if key.startswith("reports/") else None)
        if p is None:
            continue
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            if not p.exists() or p.read_bytes() != body:
                p.write_bytes(body)
                n += 1
            _saved[key] = sha
        except Exception as e:
            print("persist: could not restore", key, e)
    status["restored"] = n
    print(f"persist: {store.where}: {len(rows)} files in the database, {n} restored to data/")
    save_now()                     # files the database does not have yet (first run) go up now
    return n


def save_now():
    """Upload every history file that changed since the last upload. Safe to call from any thread."""
    if not store.on:
        return 0
    n = 0
    for key, p in files().items():
        try:
            if not p.is_file() or p.stat().st_size > MAX_BYTES:
                continue
            body = p.read_bytes()
            sha = _sha(body)
            if _saved.get(key) == sha:
                continue
            store.put(key, body, sha)
            _saved[key] = sha
            n += 1
        except Exception as e:
            status["error"] = f"{key}: {e}"[:200]
    status["uploaded"] += n
    status["last_save"] = time.strftime("%Y-%m-%d %H:%M:%S")
    return n


_thread = None


def start():
    """Background saver (one thread) + a last save when the server stops."""
    global _thread
    if not store.on or _thread:
        return

    def loop():
        while True:
            time.sleep(SAVE_EVERY_S)
            try:
                save_now()
            except Exception as e:
                status["error"] = str(e)[:200]

    _thread = threading.Thread(target=loop, name="persist", daemon=True)
    _thread.start()
    atexit.register(lambda: save_now())


def view():
    keys = sorted(files())
    return {**status, "enabled": store.on, "kind": store.kind or None,
            "files": [k for k in keys if not k.startswith("reports/")], "report_files": sum(k.startswith("reports/") for k in keys),
            "note_ar": ("البيانات محفوظة بقاعدة البيانات وبترجع لحالها بعد أي إعادة تشغيل" if store.on else
                        "ما في قاعدة بيانات (DATABASE_URL): البيانات بملفات data/ بس، وعلى Render بتروح مع كل إعادة تشغيل")}
