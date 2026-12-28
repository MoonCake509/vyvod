# -*- coding: utf-8 -*-
"""Сервис продукта. Свой FastAPI, своя SQLite, свой порт.

Прокси отдаёт наружу путь /<name>/ и /api/<name>/ без переписывания,
поэтому маршруты здесь уже содержат префикс.
"""
import csv
import io
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

import db as D
import insight as I
import parser as P

NAME = 'vyvod'
BASE = '/' + NAME
API = '/api/' + NAME
PORT = 8147
ROOT = Path(__file__).resolve().parent
STATIC = ROOT / 'static'

app = FastAPI(title='Vyvod', docs_url=None, redoc_url=None, openapi_url=None)


@app.on_event('startup')
def _startup():
    D.init()


def _conn():
    return D.connect()


def _today():
    return D.today_iso()


def _day_summary(conn, d):
    row = conn.execute(
        'SELECT COALESCE(SUM(value),0) AS s FROM entries '
        "WHERE kind='expense' AND deleted=0 AND date=?", (d,)
    ).fetchone()
    sleep = conn.execute(
        "SELECT value FROM entries WHERE kind='sleep' AND deleted=0 AND date=? "
        'ORDER BY id DESC LIMIT 1', (d,)
    ).fetchone()
    water = conn.execute(
        "SELECT COALESCE(SUM(value),0) AS s FROM entries "
        "WHERE kind='water' AND deleted=0 AND date=?", (d,)
    ).fetchone()
    n = conn.execute(
        'SELECT COUNT(*) AS c FROM entries WHERE deleted=0 AND date=?', (d,)
    ).fetchone()['c']
    return {
        'expense': row['s'] or 0,
        'sleep': sleep['value'] if sleep else None,
        'water_ml': water['s'] or 0,
        'entries': n,
    }


def _state(conn):
    d = _today()
    st = D.settings_all(conn)
    try:
        hour = int(st.get('evening_hour') or 21)
    except Exception:
        hour = 21
    now = datetime.now()
    slot = 'evening' if now.hour >= hour else 'morning'
    anchors = D.anchors_for(conn, d)
    counts = {
        'entries': conn.execute('SELECT COUNT(*) AS c FROM entries WHERE deleted=0').fetchone()['c'],
        'people': conn.execute('SELECT COUNT(*) AS c FROM people').fetchone()['c'],
        'tasks_open': conn.execute('SELECT COUNT(*) AS c FROM tasks WHERE done=0').fetchone()['c'],
        'anchors': conn.execute('SELECT COUNT(*) AS c FROM anchors').fetchone()['c'],
    }
    strip = []
    for i in range(6, -1, -1):
        dd = (date.today() - timedelta(days=i)).isoformat()
        a = D.anchors_for(conn, dd)
        strip.append({
            'date': dd,
            'morning': a.get('morning', {}).get('mood'),
            'evening': a.get('evening', {}).get('mood'),
        })
    return {
        'date': d,
        'slot': slot,
        'anchors': anchors,
        'today': _day_summary(conn, d),
        'counts': counts,
        'strip': strip,
        'settings': {'name': st.get('name', ''), 'evening_hour': hour,
                     'goal': st.get('goal', '')},
        'has_any': counts['entries'] + counts['anchors'] > 0,
    }


# ── здоровье ──────────────────────────────────────────────────

@app.get('/health')
def health():
    return {'ok': True, 'service': NAME}


@app.get(BASE + '/health')
def health_base():
    return {'ok': True, 'service': NAME}


# ── статика ───────────────────────────────────────────────────

@app.get(BASE + '/')
def index():
    return FileResponse(str(STATIC / 'index.html'), headers={'Cache-Control': 'no-cache'})


@app.get(BASE + '/static/{path:path}')
def static_files(path: str):
    p = (STATIC / path).resolve()
    if not str(p).startswith(str(STATIC.resolve())) or not p.is_file():
        return JSONResponse({'error': 'not found'}, status_code=404)
    return FileResponse(str(p), headers={'Cache-Control': 'no-cache'})


# ── состояние и якоря ─────────────────────────────────────────

@app.get(API + '/state')
def state():
    conn = _conn()
    try:
        return _state(conn)
    finally:
        conn.close()


@app.post(API + '/anchor')
async def anchor(req: Request):
    body = await req.json()
    slot = str(body.get('slot') or 'morning')
    if slot not in ('morning', 'evening'):
        return JSONResponse({'error': 'slot'}, status_code=400)
    try:
        mood = int(body.get('mood'))
    except Exception:
        return JSONResponse({'error': 'mood'}, status_code=400)
    if not 1 <= mood <= 5:
        return JSONResponse({'error': 'mood'}, status_code=400)
    note = (body.get('note') or '').strip() or None
    conn = _conn()
    try:
        D.set_anchor(conn, slot, mood, note)
        words = {1: 'тяжело', 2: 'грустно', 3: 'ровно', 4: 'хорошо', 5: 'отлично'}
        return {'ok': True, 'recorded': 'Якорь поставлен: {}'.format(words[mood]),
                'state': _state(conn)}
    finally:
        conn.close()


# ── голос и отмена ────────────────────────────────────────────

@app.post(API + '/voice')
async def voice(req: Request):
    body = await req.json()
    text = str(body.get('text') or '').strip()
    conn = _conn()
    try:
        res = P.parse(text, conn)
        res['state'] = _state(conn)
        return res
    finally:
        conn.close()


@app.post(API + '/undo')
async def undo(req: Request):
    body = await req.json()
    utype = str(body.get('type') or 'entry')
    try:
        uid = int(body.get('id'))
    except Exception:
        return JSONResponse({'error': 'id'}, status_code=400)
    conn = _conn()
    try:
        if utype == 'person':
            cur = conn.execute('DELETE FROM people WHERE id=?', (uid,))
            conn.commit()
            if not cur.rowcount:
                return JSONResponse({'error': 'not found'}, status_code=404)
            return {'ok': True, 'recorded': 'Отменено', 'state': _state(conn)}
        row = conn.execute('SELECT kind FROM entries WHERE id=? AND deleted=0', (uid,)).fetchone()
        if not row:
            return JSONResponse({'error': 'not found'}, status_code=404)
        D.soft_delete_entry(conn, uid)
        if row['kind'] == 'task':
            conn.execute('DELETE FROM tasks WHERE id IN '
                         "(SELECT CAST(json_extract(meta,'$.task_id') AS INTEGER) FROM entries WHERE id=?)",
                         (uid,))
            conn.commit()
        return {'ok': True, 'recorded': 'Отменено', 'state': _state(conn)}
    finally:
        conn.close()


# ── вывод дня ────────────────────────────────────────────────

@app.get(API + '/insight')
def insight(force: int = 0):
    conn = _conn()
    try:
        return I.get_insight(conn, force=bool(force))
    finally:
        conn.close()


@app.post(API + '/action')
async def action(req: Request):
    body = await req.json()
    try:
        aid = int(body.get('id'))
    except Exception:
        return JSONResponse({'error': 'id'}, status_code=400)
    status = str(body.get('status') or 'done')
    if status not in ('done', 'skipped', 'open'):
        return JSONResponse({'error': 'status'}, status_code=400)
    conn = _conn()
    try:
        row = I.set_action_status(conn, aid, status, body.get('result'))
        if not row:
            return JSONResponse({'error': 'not found'}, status_code=404)
        return {'ok': True, 'action': dict(row)}
    finally:
        conn.close()


# ── поиск, архив, экспорт ────────────────────────────────────

@app.get(API + '/search')
def search(q: str = ''):
    """Поиск по записям, людям и делам. Фильтрация в Python: SQLite lower()/LIKE
    не понимают регистр кириллицы, поэтому «Игорь» не находился по запросу «игорь»."""
    q = (q or '').strip()
    ql = q.lower()
    conn = _conn()
    try:
        out = []

        def hay(*parts):
            return ' '.join(str(p) for p in parts if p is not None).lower()

        rows = conn.execute(
            'SELECT id, date, kind, value, text, meta FROM entries WHERE deleted=0 '
            'ORDER BY id DESC LIMIT 500'
        ).fetchall()
        for r in rows:
            if ql and ql not in hay(r['kind'], r['text'], r['meta'], r['value']):
                continue
            out.append({'type': 'entry', 'id': r['id'], 'date': r['date'], 'kind': r['kind'],
                        'value': r['value'], 'text': r['text'], 'meta': r['meta']})
            if len(out) >= 60:
                break

        people = conn.execute(
            'SELECT id, name, circle, last_contact FROM people '
            'ORDER BY COALESCE(last_contact, \'\') DESC LIMIT 200'
        ).fetchall()
        for p in people:
            if ql and ql not in hay(p['name'], p['circle']):
                continue
            out.append({'type': 'person', 'id': p['id'], 'text': p['name'],
                        'circle': p['circle'], 'date': p['last_contact']})

        tasks = conn.execute(
            'SELECT id, title, done, due FROM tasks ORDER BY done ASC, id DESC LIMIT 200'
        ).fetchall()
        for t in tasks:
            if ql and ql not in hay(t['title']):
                continue
            out.append({'type': 'task', 'id': t['id'], 'text': t['title'],
                        'done': bool(t['done']), 'date': t['due']})
        return {'q': q, 'items': out}
    finally:
        conn.close()


@app.get(API + '/history')
def history(days: int = 14):
    conn = _conn()
    try:
        snaps = I.build_days(conn, max(1, min(days, 60)))
        return {'days': snaps}
    finally:
        conn.close()


@app.get(API + '/export')
def export(format: str = 'json'):
    conn = _conn()
    try:
        if format == 'csv':
            # Полный экспорт: все сущности в одной таблице, колонка section различает их.
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(['id', 'ts', 'date', 'kind', 'value', 'text', 'meta', 'source', 'section'])
            for r in conn.execute('SELECT * FROM entries WHERE deleted=0 ORDER BY id'):
                w.writerow([r['id'], r['ts'], r['date'], r['kind'], r['value'],
                            r['text'], r['meta'], r['source'], 'entries'])
            for r in conn.execute('SELECT * FROM anchors ORDER BY date, slot'):
                w.writerow([r['id'], r['ts'], r['date'], 'anchor', r['mood'], r['note'],
                            json.dumps({'slot': r['slot']}, ensure_ascii=False), 'app', 'anchors'])
            for r in conn.execute('SELECT * FROM people ORDER BY id'):
                w.writerow([r['id'], r['created_ts'], r['last_contact'], 'person', None, r['name'],
                            json.dumps({'circle': r['circle'], 'note': r['note']}, ensure_ascii=False),
                            'app', 'people'])
            for r in conn.execute('SELECT * FROM tasks ORDER BY id'):
                w.writerow([r['id'], r['created_ts'], r['due'], 'task', r['done'], r['title'],
                            json.dumps({'done_ts': r['done_ts']}, ensure_ascii=False), 'app', 'tasks'])
            for r in conn.execute('SELECT * FROM actions ORDER BY id'):
                w.writerow([r['id'], r['created_ts'], r['date'], 'action', None, r['text'],
                            json.dumps({'status': r['status'], 'result': r['result'],
                                        'closed_ts': r['closed_ts']}, ensure_ascii=False),
                            'app', 'actions'])
            for r in conn.execute('SELECT * FROM insights ORDER BY date'):
                w.writerow([None, r['created_ts'], r['date'], 'insight', None, r['text'],
                            json.dumps({'action': r['action'], 'source': r['source'],
                                        'why': r['why']}, ensure_ascii=False),
                            r['source'] or 'app', 'insights'])
            for p in D.patterns_get(conn):
                w.writerow([None, None, None, 'pattern', None, str(p), None, 'app', 'patterns'])
            for k, v in D.settings_all(conn).items():
                w.writerow([None, None, None, 'setting', None, k,
                            json.dumps({k: v}, ensure_ascii=False), 'app', 'settings'])
            data = buf.getvalue().encode('utf-8-sig')
            return Response(content=data, media_type='text/csv; charset=utf-8', headers={
                'Content-Disposition': 'attachment; filename="vyvod-export.csv"'})
        payload = {
            'exported_at': D.now_iso(),
            'product': NAME,
            'settings': D.settings_all(conn),
            'entries': [dict(r) for r in conn.execute('SELECT * FROM entries WHERE deleted=0 ORDER BY id')],
            'anchors': [dict(r) for r in conn.execute('SELECT * FROM anchors ORDER BY date')],
            'people': [dict(r) for r in conn.execute('SELECT * FROM people ORDER BY id')],
            'tasks': [dict(r) for r in conn.execute('SELECT * FROM tasks ORDER BY id')],
            'actions': [dict(r) for r in conn.execute('SELECT * FROM actions ORDER BY id')],
            'patterns': D.patterns_get(conn),
            'insights': [dict(r) for r in conn.execute('SELECT * FROM insights ORDER BY date')],
        }
        data = json.dumps(payload, ensure_ascii=False, indent=1).encode('utf-8')
        return Response(content=data, media_type='application/json; charset=utf-8', headers={
            'Content-Disposition': 'attachment; filename="vyvod-export.json"'})
    finally:
        conn.close()


# ── настройки ────────────────────────────────────────────────

@app.get(API + '/settings')
def get_settings():
    conn = _conn()
    try:
        return D.settings_all(conn)
    finally:
        conn.close()


@app.post(API + '/settings')
async def post_settings(req: Request):
    body = await req.json()
    conn = _conn()
    try:
        for k in ('name', 'evening_hour', 'goal'):
            if k in body:
                v = str(body[k]).strip()
                if k == 'evening_hour':
                    try:
                        v = str(max(0, min(23, int(v))))
                    except Exception:
                        v = '21'
                D.setting_set(conn, k, v)
        return {'ok': True, 'settings': D.settings_all(conn), 'state': _state(conn)}
    finally:
        conn.close()


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=PORT, log_level='info')
