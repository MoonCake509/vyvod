# -*- coding: utf-8 -*-
"""База данных продукта. Своя SQLite data.db, созданная с нуля.

Таблицы:
  entries  — единый журнал фактов (траты, доходы, сон, вода, настроение, дела, контакты)
  anchors  — якорные моменты дня: утро/вечер, одно касание
  people   — база людей (без отдельной вкладки: доступ через поиск и голос)
  tasks    — дела
  daily    — слепки дня (компактные, для ИИ)
  insights — кэш ежедневного вывода
  actions  — одно действие дня и его проверка (петля «действие → результат»)
  profile  — наблюдения о человеке (patterns ≤ 12)
  settings — имя, порог вечера
"""
import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / 'data.db'
_lock = threading.Lock()

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS entries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  date TEXT NOT NULL,
  kind TEXT NOT NULL,
  value REAL,
  text TEXT,
  meta TEXT,
  source TEXT DEFAULT 'voice',
  deleted INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_entries_date ON entries(date);
CREATE INDEX IF NOT EXISTS idx_entries_kind ON entries(kind);

CREATE TABLE IF NOT EXISTS anchors (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  slot TEXT NOT NULL,
  mood INTEGER NOT NULL,
  note TEXT,
  ts TEXT NOT NULL,
  UNIQUE(date, slot)
);

CREATE TABLE IF NOT EXISTS people (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  circle TEXT DEFAULT 'знакомый',
  note TEXT,
  last_contact TEXT,
  created_ts TEXT
);

CREATE TABLE IF NOT EXISTS tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL,
  due TEXT,
  done INTEGER DEFAULT 0,
  created_ts TEXT,
  done_ts TEXT
);

CREATE TABLE IF NOT EXISTS daily (
  date TEXT PRIMARY KEY,
  snapshot TEXT NOT NULL,
  created_ts TEXT
);

CREATE TABLE IF NOT EXISTS insights (
  date TEXT PRIMARY KEY,
  text TEXT,
  action TEXT,
  source TEXT,
  why TEXT,
  created_ts TEXT
);

CREATE TABLE IF NOT EXISTS actions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  text TEXT NOT NULL,
  status TEXT DEFAULT 'open',
  result TEXT,
  created_ts TEXT,
  closed_ts TEXT
);
CREATE INDEX IF NOT EXISTS idx_actions_date ON actions(date);

CREATE TABLE IF NOT EXISTS profile (
  key TEXT PRIMARY KEY,
  value TEXT,
  updated_ts TEXT
);

CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT
);
"""


def now_iso() -> str:
    return datetime.now().isoformat(timespec='seconds')


def today_iso() -> str:
    return date.today().isoformat()


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute('PRAGMA journal_mode=WAL')
    return conn


def init() -> None:
    with _lock:
        conn = connect()
        try:
            conn.executescript(SCHEMA)
            conn.commit()
        finally:
            conn.close()


# ── настройки ────────────────────────────────────────────────

def setting_get(conn, key, default=None):
    row = conn.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return row['value'] if row else default


def setting_set(conn, key, value) -> None:
    conn.execute(
        'INSERT INTO settings(key, value) VALUES(?, ?) '
        'ON CONFLICT(key) DO UPDATE SET value=excluded.value',
        (key, str(value)),
    )
    conn.commit()


def settings_all(conn) -> dict:
    rows = conn.execute('SELECT key, value FROM settings').fetchall()
    out = {r['key']: r['value'] for r in rows}
    out.setdefault('name', '')
    out.setdefault('evening_hour', '21')
    return out


# ── записи ────────────────────────────────────────────────────

def add_entry(conn, kind, value=None, text=None, meta=None, source='voice', dt=None) -> int:
    ts = dt or now_iso()
    d = ts[:10]
    cur = conn.execute(
        'INSERT INTO entries(ts, date, kind, value, text, meta, source) VALUES(?,?,?,?,?,?,?)',
        (ts, d, kind, value, text, json.dumps(meta or {}, ensure_ascii=False), source),
    )
    conn.commit()
    return cur.lastrowid


def soft_delete_entry(conn, entry_id) -> bool:
    cur = conn.execute('UPDATE entries SET deleted=1 WHERE id=? AND deleted=0', (entry_id,))
    conn.commit()
    return cur.rowcount > 0


def set_anchor(conn, slot, mood, note=None, d=None) -> dict:
    d = d or today_iso()
    ts = now_iso()
    conn.execute(
        'INSERT INTO anchors(date, slot, mood, note, ts) VALUES(?,?,?,?,?) '
        'ON CONFLICT(date, slot) DO UPDATE SET mood=excluded.mood, note=excluded.note, ts=excluded.ts',
        (d, slot, int(mood), note, ts),
    )
    conn.commit()
    return {'date': d, 'slot': slot, 'mood': int(mood), 'note': note, 'ts': ts}


def anchors_for(conn, d):
    rows = conn.execute('SELECT slot, mood, note, ts FROM anchors WHERE date=?', (d,)).fetchall()
    return {r['slot']: {'mood': r['mood'], 'note': r['note'], 'ts': r['ts']} for r in rows}


def add_person(conn, name, circle='знакомый', note=None) -> int:
    cur = conn.execute(
        'INSERT INTO people(name, circle, note, created_ts) VALUES(?,?,?,?)',
        (name, circle, note, now_iso()),
    )
    conn.commit()
    return cur.lastrowid


def touch_person(conn, name, when=None) -> int:
    row = conn.execute('SELECT id FROM people WHERE lower(name)=lower(?)', (name,)).fetchone()
    if not row:
        return add_person(conn, name)
    conn.execute('UPDATE people SET last_contact=? WHERE id=?', (when or today_iso(), row['id']))
    conn.commit()
    return row['id']


def add_task(conn, title, due=None) -> int:
    cur = conn.execute(
        'INSERT INTO tasks(title, due, created_ts) VALUES(?,?,?)', (title, due, now_iso())
    )
    conn.commit()
    return cur.lastrowid


def close_task(conn, task_id) -> bool:
    cur = conn.execute(
        'UPDATE tasks SET done=1, done_ts=? WHERE id=? AND done=0', (now_iso(), task_id)
    )
    conn.commit()
    return cur.rowcount > 0


def open_tasks(conn, limit=20):
    rows = conn.execute(
        'SELECT id, title, due, created_ts FROM tasks WHERE done=0 ORDER BY id DESC LIMIT ?',
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


# ── профиль ───────────────────────────────────────────────────

def profile_get(conn, key, default=None):
    row = conn.execute('SELECT value FROM profile WHERE key=?', (key,)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row['value'])
    except Exception:
        return row['value']


def profile_set(conn, key, value) -> None:
    conn.execute(
        'INSERT INTO profile(key, value, updated_ts) VALUES(?,?,?) '
        'ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_ts=excluded.updated_ts',
        (key, json.dumps(value, ensure_ascii=False), now_iso()),
    )
    conn.commit()


MAX_PATTERNS = 12


def patterns_get(conn) -> list:
    return profile_get(conn, 'patterns', []) or []


def patterns_merge(conn, new_items) -> list:
    """Новые наблюдения добавляются в начало, дубли выкидываются, максимум 12."""
    cur = patterns_get(conn)
    seen = {p.strip().lower() for p in cur}
    out = []
    for item in new_items or []:
        s = ' '.join(str(item).split())[:90]
        if not s or s.lower() in seen:
            continue
        seen.add(s.lower())
        out.append(s)
    merged = (out + cur)[:MAX_PATTERNS]
    profile_set(conn, 'patterns', merged)
    return merged
