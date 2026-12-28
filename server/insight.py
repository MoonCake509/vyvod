# -*- coding: utf-8 -*-
"""Ежедневный вывод: слепки дня → правила → LLM → кэш на дату.

Правила работают без сети и без ключа. LLM вызывается только если ключ есть,
и при любой ошибке подменяется правилами. Тексты короткие, на «ты», без диагнозов.
"""
import json
import os
import re
import urllib.request
from datetime import date, timedelta
from pathlib import Path

from db import (
    BASE_DIR, MAX_PATTERNS, patterns_get, patterns_merge,
    settings_all, now_iso, today_iso,
)

ENV_FILES = [BASE_DIR / '.env', Path(r'R:\life-os\.env')]
DEFAULT_URL = 'https://routerai.ru/api/v1/chat/completions'
DEFAULT_MODEL = 'deepseek/deepseek-v4.1-flash-1214'
MAX_TEXT = 220
MAX_ACTION = 60
WATER_NORM_ML = 1400
SLEEP_LOW = 6.0
FENCE = chr(96) * 3

SYSTEM_PROMPT = """Ты — спокойный помощник в личном приложении. Ты видишь компактные слепки последних дней и короткие наблюдения о человеке. Твоя работа — сделать вывод и дать ОДНО маленькое действие на сегодня.

Пиши на русском, на «ты», без восклицательных знаков, без диагнозов, без медицины и лекарств, без «вы должны», без общих советов. Не используй слова «супер», «отлично», «молодец», «постарайся», «рекомендуется». Не начинай с «Привет».

Опора на известные связи (это гипотезы, а не диагноз):
- сон: меньше 6 часов — днём хуже настроение; оптимум 7–9 часов;
- вода: около 1,4–2 л в день;
- движение: 150–300 минут активности в неделю, 6000–8000 шагов в день;
- контакт с близкими людьми связан с удовлетворённостью жизнью;
- экран за час до сна ухудшает сон.

Если данных мало — так и скажи коротко и предложи один простой шаг. Не выдумывай то, чего нет в слепках.

Верни строго JSON без пояснений:
{"text": "1–2 предложения вывода, до 200 символов", "action": "одно короткое действие на сегодня, до 55 символов", "patterns": ["новое наблюдение о человеке, до 80 символов"]}
patterns — 0–2 устойчивых наблюдения о человеке: только то, что повторяется или явно следует из данных. Не записывай факты одного дня и даты («27 декабря сон 7 часов») — для этого есть слепки. Один факт — одно наблюдение. Не записывай наблюдения об отсутствии данных: они быстро устаревают."""


def _read_env(path: Path) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding='utf-8', errors='ignore').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    except Exception:
        pass
    return out


def env() -> dict:
    out = {}
    for f in ENV_FILES:
        out.update(_read_env(f))
    for k in ('ROUTERAI_API_KEY', 'LLM_URL', 'LLM_MODEL', 'LLM_TIMEOUT', 'LLM_OFF'):
        if os.environ.get(k):
            out[k] = os.environ[k]
    return out


def llm_available() -> bool:
    e = env()
    return e.get('LLM_OFF') != '1' and bool(e.get('ROUTERAI_API_KEY'))


def _llm_call(url, key, model, timeout, ctx, max_tokens):
    body = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': ctx},
        ],
        'temperature': 0.3,
        'max_tokens': max_tokens,
        'stream': False,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'Authorization': 'Bearer ' + key},
        method='POST',
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode('utf-8', 'replace')
    data = json.loads(raw)
    ch = data['choices'][0]
    content = ch['message'].get('content')
    if isinstance(content, list):
        content = ''.join(p.get('text', '') for p in content if isinstance(p, dict))
    return str(content or '').strip(), ch.get('finish_reason')


def _parse_json(content):
    content = (content or '').replace(FENCE, '').strip()
    if content.lower().startswith('json'):
        content = content[4:].strip()
    m = re.search(r'\{.*\}', content, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except Exception:
        return None
    text = re.sub(r'\s+', ' ', str(obj.get('text') or '')).strip()
    action = re.sub(r'\s+', ' ', str(obj.get('action') or '')).strip()
    if len(text) < 8:
        return None
    pats = obj.get('patterns') or []
    if not isinstance(pats, list):
        pats = []
    pats = [re.sub(r'\s+', ' ', str(p)).strip()[:90] for p in pats if str(p).strip()][:3]
    return {'text': text[:MAX_TEXT], 'action': action[:MAX_ACTION], 'patterns': pats}


def llm_insight(ctx):
    """Живой вызов. Модель reasoning: при маленьком лимите рассуждение съедает
    весь бюджет и content пустой, поэтому 1000 и один ретрай на 1600."""
    e = env()
    if e.get('LLM_OFF') == '1' or not e.get('ROUTERAI_API_KEY'):
        return None
    url = e.get('LLM_URL') or DEFAULT_URL
    model = e.get('LLM_MODEL') or DEFAULT_MODEL
    try:
        timeout = float(e.get('LLM_TIMEOUT') or 8)
    except Exception:
        timeout = 8.0
    key = e['ROUTERAI_API_KEY']
    for max_tokens in (1000, 1600):
        try:
            content, finish = _llm_call(url, key, model, timeout, ctx, max_tokens)
        except Exception:
            return None
        if content:
            parsed = _parse_json(content)
            if parsed:
                return parsed
        if finish != 'length':
            return None
    return None


def day_snapshot(conn, d):
    a = conn.execute('SELECT slot, mood FROM anchors WHERE date=?', (d,)).fetchall()
    moods = {r['slot']: r['mood'] for r in a}

    def agg(kind):
        row = conn.execute(
            'SELECT COALESCE(SUM(value),0) AS s, COUNT(*) AS n FROM entries '
            'WHERE kind=? AND deleted=0 AND date=?', (kind, d)
        ).fetchone()
        return (row['s'] if row['n'] else None), row['n']

    # сон не суммируется: за день берём последнюю запись, иначе «7 ч» и «5,5 ч» дают 12,5
    srow = conn.execute(
        "SELECT value FROM entries WHERE kind='sleep' AND deleted=0 AND date=? "
        'ORDER BY id DESC LIMIT 1', (d,)
    ).fetchone()
    sleep = srow['value'] if srow else None
    water, _ = agg('water')
    expense, _ = agg('expense')
    income, _ = agg('income')
    contacts = conn.execute(
        "SELECT COUNT(*) AS c FROM entries WHERE kind='contact' AND deleted=0 AND date=?", (d,)
    ).fetchone()['c']
    tasks_done = conn.execute(
        'SELECT COUNT(*) AS c FROM tasks WHERE done=1 AND done_ts LIKE ?', (d + '%',)
    ).fetchone()['c']
    has_any = bool(a) or any(v is not None for v in (sleep, water, expense, income)) \
        or contacts or tasks_done
    return {
        'date': d,
        'morning': moods.get('morning'),
        'evening': moods.get('evening'),
        'sleep': sleep,
        'water_ml': water,
        'expense': expense,
        'income': income,
        'contacts': contacts,
        'tasks_done': tasks_done,
        'has_any': bool(has_any),
    }


def build_days(conn, days=14):
    today = date.today()
    out = []
    for i in range(days - 1, -1, -1):
        d = (today - timedelta(days=i)).isoformat()
        snap = day_snapshot(conn, d)
        out.append(snap)
        conn.execute(
            'INSERT INTO daily(date, snapshot, created_ts) VALUES(?,?,?) '
            'ON CONFLICT(date) DO UPDATE SET snapshot=excluded.snapshot, created_ts=excluded.created_ts',
            (d, json.dumps(snap, ensure_ascii=False), now_iso()),
        )
    conn.commit()
    return out


def _vals(days, key):
    return [(d['date'], d[key]) for d in days if d.get(key) is not None]


def _last_n(days, key, n):
    v = _vals(days, key)
    return v[-n:]


def _avg(vals):
    vals = [v for _, v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _fmt_hours(v):
    return '{:.1f}'.format(v).replace('.0', '').replace('.', ',')


def rules_engine(conn, days):
    """Возвращает {text, action, why[]} без сети."""
    why = []
    today = days[-1]
    any_data = any(d['has_any'] for d in days)

    if not any_data:
        return {
            'text': 'Пока нет данных. Поставь якорь настроения — и завтра появится первый вывод.',
            'action': 'Поставь утренний якорь',
            'why': ['За 14 дней нет ни одного якоря и ни одной записи'],
        }

    sleep = _vals(days, 'sleep')
    water = _vals(days, 'water_ml')
    evenings = _vals(days, 'evening')
    expenses = _vals(days, 'expense')

    last3 = [v for _, v in _last_n(days, 'sleep', 3)]
    if len(last3) >= 3 and all(v < SLEEP_LOW for v in last3):
        why.append('Сон за 3 ночи: ' + ' / '.join(_fmt_hours(v) + ' ч' for v in last3))
        ev = [v for _, v in _last_n(days, 'evening', 3)]
        if ev:
            why.append('Вечернее настроение: ' + ' / '.join(str(int(v)) for v in ev))
        if ev:
            text = ('Три ночи подряд меньше 6 часов сна. Днём настроение обычно ниже, '
                    'и вечером это видно по твоим же якорям.')
        else:
            text = ('Три ночи подряд меньше 6 часов сна. Днём настроение обычно ниже, '
                    'и вернуть его проще всего сном.')
        return {'text': text, 'action': 'Лечь сегодня до 23:30', 'why': why}

    last_sleep = None
    for d in reversed(days):
        if d['sleep'] is not None:
            last_sleep = d
            break
    if last_sleep and last_sleep['sleep'] < SLEEP_LOW:
        why.append('Сон {}: {} ч'.format(last_sleep['date'], _fmt_hours(last_sleep['sleep'])))
        return {
            'text': 'Последняя ночь — {} ч. Это меньше 6, день будет тяжелее обычного.'.format(
                _fmt_hours(last_sleep['sleep'])),
            'action': 'Лечь сегодня до 23:00',
            'why': why,
        }

    ev2 = [v for _, v in _last_n(days, 'evening', 2)]
    if len(ev2) >= 2 and all(v <= 2 for v in ev2):
        why.append('Вечернее настроение за 2 дня: ' + ' / '.join(str(int(v)) for v in ev2))
        return {
            'text': 'Два вечера подряд низкое настроение. Стоит проверить, что тянет вниз.',
            'action': 'Напиши одному близкому человеку',
            'why': why,
        }

    w3 = [v for _, v in _last_n(days, 'water_ml', 3)]
    if len(w3) >= 3 and all(v < WATER_NORM_ML for v in w3):
        why.append('Вода за 3 дня: ' + ' / '.join('{:.0f} мл'.format(v) for v in w3))
        return {
            'text': 'Три дня меньше 1,4 л воды. Это нижняя граница нормы.',
            'action': 'Поставь стакан воды на стол с утра',
            'why': why,
        }

    people_n = conn.execute('SELECT COUNT(*) AS c FROM people').fetchone()['c']
    if people_n:
        row = conn.execute('SELECT MAX(last_contact) AS m FROM people').fetchone()
        last = row['m']
        if last:
            try:
                gap = (date.today() - date.fromisoformat(last)).days
            except Exception:
                gap = 0
            if gap >= 14:
                why.append('Последний контакт с людьми: {} дней назад'.format(gap))
                return {
                    'text': 'С людьми из базы не было контакта {} дней. Связь с близкими — '
                            'одна из самых сильных опор настроения.'.format(gap),
                    'action': 'Напиши одному человеку из базы',
                    'why': why,
                }

    if len(expenses) >= 4:
        last_d, last_v = expenses[-1]
        base = _avg(expenses[:-1])
        if base and base > 0 and last_v > base * 1.5:
            why.append('Расходы {}: {:.0f} ₽ против средних {:.0f} ₽'.format(last_d, last_v, base))
            return {
                'text': 'Последний день по расходам в полтора раза выше твоей обычной суммы.',
                'action': 'Посмотри, что было лишним',
                'why': why,
            }

    open_n = conn.execute('SELECT COUNT(*) AS c FROM tasks WHERE done=0').fetchone()['c']
    if open_n >= 5:
        why.append('Открытых дел: {}'.format(open_n))
        return {
            'text': 'Набралось {} открытых дел. Список сам по себе не разгружает.'.format(open_n),
            'action': 'Закрой одно самое маленькое дело',
            'why': why,
        }

    if not today['has_any'] and len(days) > 1 and days[-2]['has_any']:
        why.append('За сегодня нет ни одного якоря и ни одной записи')
        return {
            'text': 'Сегодня пока пусто. Пропуск ничего не ломает — просто вернись одним касанием.',
            'action': 'Поставь вечерний якорь',
            'why': why,
        }

    parts = []
    if sleep:
        parts.append('сон {} ч'.format(_fmt_hours(sleep[-1][1])))
    if water:
        parts.append('вода {:.1f} л'.format(water[-1][1] / 1000.0))
    if evenings:
        parts.append('настроение {} из 5'.format(int(evenings[-1][1])))
    why.append('Последние данные: ' + (', '.join(parts) if parts else 'только якоря'))
    if parts:
        return {
            'text': 'Ровный период: ' + ', '.join(parts) + '. Ничего не выбивается.',
            'action': 'Продолжай в том же ритме',
            'why': why,
        }
    return {
        'text': 'Данных пока мало, но якоря стоят. Через пару дней появится первый вывод по сну и воде.',
        'action': 'Добавь одну запись голосом',
        'why': why,
    }


def build_context(conn, days):
    st = settings_all(conn)
    lines = []
    if st.get('name'):
        lines.append('Человек: {}'.format(st['name']))
    if st.get('goal'):
        lines.append('Цель: {}'.format(st['goal']))
    lines.append('Слепки за {} дней (дата; утро; вечер; сон ч; вода мл; расход ₽; доход ₽; контакты; дела):'.format(len(days)))
    for d in days:
        lines.append('{}; {}; {}; {}; {}; {}; {}; {}; {}'.format(
            d['date'],
            d['morning'] if d['morning'] is not None else '-',
            d['evening'] if d['evening'] is not None else '-',
            _fmt_hours(d['sleep']) if d['sleep'] is not None else '-',
            '{:.0f}'.format(d['water_ml']) if d['water_ml'] is not None else '-',
            '{:.0f}'.format(d['expense']) if d['expense'] is not None else '-',
            '{:.0f}'.format(d['income']) if d['income'] is not None else '-',
            d['contacts'],
            d['tasks_done'],
        ))
    pats = patterns_get(conn)
    if pats:
        lines.append('Известные наблюдения (не повторяй их):')
        for p in pats[:MAX_PATTERNS]:
            lines.append('- ' + p)
    prev = conn.execute(
        'SELECT date, text, status FROM actions ORDER BY id DESC LIMIT 3'
    ).fetchall()
    if prev:
        lines.append('Прошлые рекомендации:')
        for r in prev:
            lines.append('- {}: {} — {}'.format(r['date'], r['text'], r['status']))
    return chr(10).join(lines)


def _action_state(conn, d):
    row = conn.execute(
        'SELECT id, status FROM actions WHERE date=? ORDER BY id DESC LIMIT 1', (d,)
    ).fetchone()
    if not row:
        return None, None
    status = row['status'] if row['status'] in ('done', 'skipped') else None
    return row['id'], status


def get_insight(conn, force=False):
    d = today_iso()
    row = conn.execute('SELECT * FROM insights WHERE date=?', (d,)).fetchone()
    if row and not force:
        try:
            why = json.loads(row['why'] or '[]')
        except Exception:
            why = []
        aid, astatus = _action_state(conn, d)
        return {
            'date': d, 'text': row['text'], 'action': row['action'],
            'source': row['source'], 'cached': True, 'why': why,
            'patterns': patterns_get(conn), 'action_id': aid, 'action_status': astatus,
        }

    days = build_days(conn, 14)
    rule = rules_engine(conn, days)
    source = 'rules'
    text, action, why = rule['text'], rule['action'], rule['why']
    patterns = []

    if llm_available():
        ctx = build_context(conn, days)
        got = llm_insight(ctx)
        if got:
            source = 'llm'
            text, action = got['text'], got['action']
            patterns = got.get('patterns') or []
            why = rule['why'] or ['Вывод сделан моделью по слепкам последних дней']

    if patterns:
        patterns_merge(conn, patterns)

    conn.execute(
        'INSERT INTO insights(date, text, action, source, why, created_ts) VALUES(?,?,?,?,?,?) '
        'ON CONFLICT(date) DO UPDATE SET text=excluded.text, action=excluded.action, '
        'source=excluded.source, why=excluded.why, created_ts=excluded.created_ts',
        (d, text, action, source, json.dumps(why, ensure_ascii=False), now_iso()),
    )
    conn.commit()
    _ensure_action(conn, d, action)
    aid, astatus = _action_state(conn, d)
    return {
        'date': d, 'text': text, 'action': action, 'source': source, 'cached': False,
        'why': why, 'patterns': patterns_get(conn), 'action_id': aid, 'action_status': astatus,
    }


def _action_id(conn, d):
    row = conn.execute('SELECT id FROM actions WHERE date=? ORDER BY id DESC LIMIT 1', (d,)).fetchone()
    return row['id'] if row else None


def _ensure_action(conn, d, text):
    row = conn.execute('SELECT id, text FROM actions WHERE date=? ORDER BY id DESC LIMIT 1', (d,)).fetchone()
    if row and row['text'] == text:
        return row['id']
    cur = conn.execute(
        'INSERT INTO actions(date, text, status, created_ts) VALUES(?,?,?,?)',
        (d, text, 'open', now_iso()),
    )
    conn.commit()
    return cur.lastrowid


def set_action_status(conn, action_id, status, result=None):
    row = conn.execute('SELECT id FROM actions WHERE id=?', (action_id,)).fetchone()
    if not row:
        return None
    conn.execute(
        'UPDATE actions SET status=?, result=?, closed_ts=? WHERE id=?',
        (status, result, now_iso(), action_id),
    )
    conn.commit()
    return conn.execute('SELECT * FROM actions WHERE id=?', (action_id,)).fetchone()
