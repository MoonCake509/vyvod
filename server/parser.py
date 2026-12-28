# -*- coding: utf-8 -*-
"""Разбор русских фраз в факты. Свой, написанный с нуля.

Правила простые и предсказуемые: сначала определяем намерение по ключевым словам,
потом достаём число. Ответ всегда содержит «что услышал» и «что записал»,
чтобы человек мог проверить и отменить.
"""
import re
from datetime import date, timedelta

from db import (
    add_entry, add_person, add_task, close_task, open_tasks, touch_person,
)

NUM_WORDS = {
    'ноль': 0, 'один': 1, 'одна': 1, 'одно': 1, 'два': 2, 'две': 2, 'три': 3,
    'четыре': 4, 'пять': 5, 'шесть': 6, 'семь': 7, 'восемь': 8, 'девять': 9,
    'десять': 10, 'одиннадцать': 11, 'двенадцать': 12, 'тринадцать': 13,
    'четырнадцать': 14, 'пятнадцать': 15, 'шестнадцать': 16, 'семнадцать': 17,
    'восемнадцать': 18, 'девятнадцать': 19, 'двадцать': 20, 'тридцать': 30,
    'сорок': 40, 'пятьдесят': 50, 'шестьдесят': 60, 'семьдесят': 70,
    'восемьдесят': 80, 'девяносто': 90, 'сто': 100, 'двести': 200, 'триста': 300,
    'четыреста': 400, 'пятьсот': 500, 'шестьсот': 600, 'семьсот': 700,
    'восемьсот': 800, 'девятьсот': 900, 'тысяча': 1000, 'тысячи': 1000,
    'тысяч': 1000, 'полтора': 1.5, 'полторы': 1.5, 'пол': 0.5, 'половина': 0.5,
}

CATEGORIES = {
    'еда': ('кофе', 'кафе', 'еда', 'еду', 'обед', 'ужин', 'завтрак', 'продукт',
            'магазин', 'хлеб', 'молоко', 'ресторан', 'пицц', 'суши', 'перекус'),
    'транспорт': ('такси', 'метро', 'автобус', 'бензин', 'заправк', 'парковк',
                  'проезд', 'билет', 'машин', 'каршеринг'),
    'дом': ('квартплат', 'аренд', 'жкх', 'коммуналк', 'ремонт', 'мебел', 'уборк',
            'интернет', 'свет', 'вода', 'хими', 'посуд'),
    'здоровье': ('аптек', 'врач', 'лекарств', 'стоматолог', 'анализ', 'клиник',
                 'витамин', 'спортзал', 'массаж'),
    'досуг': ('кино', 'игр', 'концерт', 'подписк', 'театр', 'музык', 'книг',
              'развлечен', 'подарок'),
}

SPEND_VERBS = ('потратил', 'потратила', 'потратили', 'купил', 'купила', 'заплатил',
               'заплатила', 'оплатил', 'оплатила', 'отдал', 'отдала', 'потрачено')
INCOME_WORDS = ('заработал', 'заработала', 'получил', 'получила', 'доход', 'пришло',
                'пришла', 'перевели', 'зарплат', 'аванс', 'гонорар')
SLEEP_WORDS = ('спал', 'спала', 'поспал', 'поспала', 'сон', 'спалось')
WATER_WORDS = ('выпил', 'выпила', 'стакан', 'стакана', 'стаканов', 'литр', 'литра',
               'литров', 'воды', 'воду', 'воде')
MOOD_WORDS = {'отлично': 5, 'хорошо': 4, 'нормально': 3, 'нейтрально': 3,
              'грустно': 2, 'плохо': 2, 'ужасно': 1, 'тревожно': 2, 'радостно': 5,
              'спокойно': 4, 'устал': 2, 'устала': 2, 'бодро': 5}
TASK_WORDS = ('задача', 'задачу', 'дело', 'напомни', 'напомнить', 'добавь задачу',
              'добавить задачу', 'надо', 'нужно')
CONTACT_VERBS = ('позвонил', 'позвонила', 'написал', 'написала', 'встретился',
                 'встретилась', 'повидался', 'повидалась', 'созвонился',
                 'созвонилась', 'навестил', 'навестила')
PERSON_WORDS = ('добавь человека', 'добавить человека', 'запомни человека',
                'запомнить человека', 'новый контакт', 'добавь контакт')
QUESTION_WORDS = ('покажи', 'показать', 'сколько', 'как', 'что', 'какие', 'когда',
                  'где', 'почему', 'расскажи', 'сводка', 'итог')


def norm(s: str) -> str:
    s = (s or '').lower().replace('ё', 'е')
    s = re.sub(r'[^0-9a-zа-я\s.,-]', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def money(v) -> str:
    if v is None:
        return '—'
    v = float(v)
    if abs(v - round(v)) < 0.005:
        return '{:,.0f} ₽'.format(round(v)).replace(',', ' ')
    return '{:,.2f} ₽'.format(v).replace(',', ' ')


def num_from_words(text: str):
    """Число из русских слов: «триста пятьдесят», «полтора», «две тысячи»."""
    total = 0.0
    found = False
    for w in text.split():
        w = w.strip('.,')
        if w in NUM_WORDS:
            total += NUM_WORDS[w]
            found = True
    return total if found else None


def find_number(text: str):
    m = re.search(r'(\d+(?:[.,]\d+)?)', text)
    if m:
        try:
            return float(m.group(1).replace(',', '.'))
        except Exception:
            pass
    return num_from_words(text)


def guess_category(text: str) -> str:
    for cat, words in CATEGORIES.items():
        for w in words:
            if w in text:
                return cat
    return 'прочее'


def clean_note(text: str, drop_words) -> str:
    out = text
    for w in drop_words:
        out = out.replace(w, ' ')
    out = re.sub(r'\s+', ' ', out).strip(' ,.-')
    return out


def ok(heard, kind, recorded, entry_id=None, **extra):
    d = {'ok': True, 'heard': heard, 'kind': kind, 'recorded': recorded,
         'id': entry_id,
         'undo': {'type': 'entry', 'id': entry_id} if entry_id is not None else None}
    d.update(extra)
    return d


def unknown(heard, hint=None):
    return {'ok': False, 'heard': heard, 'kind': 'unknown',
            'recorded': hint or 'Не понял. Скажи проще: «потратил 350 на кофе», '
                               '«спал 7 часов», «выпил 2 стакана воды»',
            'id': None, 'undo': None}


# ── вопросы по своим данным ───────────────────────────────────

def period_days(text: str) -> int:
    if 'недел' in text:
        return 7
    if 'месяц' in text:
        return 30
    if 'вчера' in text:
        return 1
    if 'сегодня' in text:
        return 0
    m = re.search(r'(\d+)\s*дн', text)
    if m:
        return int(m.group(1))
    return 7


def answer_question(heard, conn):
    t = norm(heard)
    days = period_days(t)
    since = (date.today() - timedelta(days=max(days, 0))).isoformat()
    if 'друз' in t or 'люд' in t or 'контакт' in t:
        rows = conn.execute(
            'SELECT name, circle, last_contact FROM people ORDER BY '
            'COALESCE(last_contact, \'\') ASC LIMIT 20'
        ).fetchall()
        if not rows:
            return {'ok': True, 'heard': heard, 'kind': 'question',
                    'recorded': 'В базе пока нет людей. Скажи: «добавь человека Игорь»',
                    'id': None, 'undo': False, 'items': []}
        items = ['{} · {}'.format(r['name'], r['circle'] or 'знакомый') for r in rows]
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Люди в базе: {}'.format(len(rows)),
                'id': None, 'undo': False, 'items': items}

    if 'потрат' in t or 'трат' in t or 'расход' in t:
        row = conn.execute(
            'SELECT COALESCE(SUM(value),0) AS s, COUNT(*) AS n FROM entries '
            'WHERE kind=\'expense\' AND deleted=0 AND date>=?', (since,)
        ).fetchone()
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Расходы за {} дн.: {} ({} зап.)'.format(
                    days or 1, money(row['s']), row['n']),
                'id': None, 'undo': False, 'items': []}

    if 'доход' in t or 'заработ' in t:
        row = conn.execute(
            'SELECT COALESCE(SUM(value),0) AS s FROM entries '
            'WHERE kind=\'income\' AND deleted=0 AND date>=?', (since,)
        ).fetchone()
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Доходы за {} дн.: {}'.format(days or 1, money(row['s'])),
                'id': None, 'undo': False, 'items': []}

    if 'сон' in t or 'спал' in t or 'выспал' in t:
        row = conn.execute(
            'SELECT AVG(value) AS a, COUNT(*) AS n FROM entries '
            'WHERE kind=\'sleep\' AND deleted=0 AND date>=?', (since,)
        ).fetchone()
        if not row['n']:
            return {'ok': True, 'heard': heard, 'kind': 'question',
                    'recorded': 'За этот период сна нет. Скажи: «спал 7 часов»',
                    'id': None, 'undo': False, 'items': []}
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Сон за {} дн.: в среднем {:.1f} ч ({} ночей)'.format(
                    days or 1, row['a'], row['n']),
                'id': None, 'undo': False, 'items': []}

    if 'настроен' in t or 'самочувств' in t:
        row = conn.execute(
            'SELECT AVG(mood) AS a, COUNT(*) AS n FROM anchors WHERE date>=?', (since,)
        ).fetchone()
        if not row['n']:
            return {'ok': True, 'heard': heard, 'kind': 'question',
                    'recorded': 'Якорей настроения за период нет',
                    'id': None, 'undo': False, 'items': []}
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Настроение за {} дн.: {:.1f} из 5 ({} якорей)'.format(
                    days or 1, row['a'], row['n']),
                'id': None, 'undo': False, 'items': []}

    if 'задач' in t or 'дел' in t:
        tasks = open_tasks(conn, 10)
        if not tasks:
            return {'ok': True, 'heard': heard, 'kind': 'question',
                    'recorded': 'Открытых дел нет', 'id': None, 'undo': False, 'items': []}
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Открытых дел: {}'.format(len(tasks)),
                'id': None, 'undo': False,
                'items': [t['title'] for t in tasks]}

    if 'вод' in t:
        row = conn.execute(
            'SELECT COALESCE(SUM(value),0) AS s FROM entries '
            'WHERE kind=\'water\' AND deleted=0 AND date>=?', (since,)
        ).fetchone()
        return {'ok': True, 'heard': heard, 'kind': 'question',
                'recorded': 'Вода за {} дн.: {:.1f} л'.format(days or 1, (row['s'] or 0) / 1000.0),
                'id': None, 'undo': False, 'items': []}

    return None


# ── основной разбор ───────────────────────────────────────────

def parse(heard: str, conn) -> dict:
    raw = (heard or '').strip()
    if not raw:
        return unknown(raw, 'Пусто. Скажи или напиши что-нибудь')
    t = norm(raw)
    if not t:
        return unknown(raw)

    # вопросы — только если есть вопросительное слово и нет явного глагола записи
    words = t.split()
    first = words[0] if words else ''
    is_question = first in QUESTION_WORDS or any(
        w in t for w in ('сколько', 'покажи', 'показать', 'какие', 'расскажи', 'сводка', 'итог')
    )
    if is_question:
        ans = answer_question(raw, conn)
        if ans:
            return ans

    # человек в базу
    for w in PERSON_WORDS:
        if t.startswith(w) or (' ' + w) in t:
            name = clean_note(t.replace(w, ' '), ())
            name = re.sub(r'^(человека|контакт|нового|новый)\s+', '', name).strip()
            if not name:
                return unknown(raw, 'Скажи имя: «добавь человека Игорь»')
            pid = add_person(conn, name.capitalize())
            return {'ok': True, 'heard': raw, 'kind': 'person',
                    'recorded': 'Человек «{}» добавлен в базу'.format(name.capitalize()),
                    'id': None, 'undo': {'type': 'person', 'id': pid}, 'person_id': pid}

    # контакт с человеком
    for v in CONTACT_VERBS:
        if v in t:
            rest = t.replace(v, ' ', 1)
            rest = re.sub(r'^(с|со)\s+', '', rest.strip())
            name = clean_note(rest, ('сегодня', 'вчера'))
            name = re.sub(r'\s+(по телефону|вчера|сегодня)$', '', name).strip()
            if not name:
                return unknown(raw, 'Скажи, с кем: «позвонил маме»')
            touch_person(conn, name.capitalize())
            eid = add_entry(conn, 'contact', None, name.capitalize(), {'verb': v})
            return ok(raw, 'contact', 'Контакт: {}'.format(name.capitalize()), eid)

    # сон
    if any(w in t for w in SLEEP_WORDS):
        v = find_number(t)
        if v is None or v <= 0 or v > 24:
            return unknown(raw, 'Сколько часов? Например: «спал 7 часов»')
        eid = add_entry(conn, 'sleep', v, None, {})
        return ok(raw, 'sleep', 'Сон: {:.1f} ч'.format(v).replace('.0', ''), eid)

    # вода
    if 'вод' in t or 'стакан' in t:
        v = find_number(t)
        if v is None:
            v = 1.0
        if 'литр' in t:
            ml = v * 1000.0
        elif 'стакан' in t:
            ml = v * 250.0
        else:
            ml = v * 250.0 if v <= 12 else v
        eid = add_entry(conn, 'water', ml, None, {})
        return ok(raw, 'water', 'Вода: {:.0f} мл'.format(ml), eid)

    # настроение
    for w, val in MOOD_WORDS.items():
        if w in t:
            eid = add_entry(conn, 'mood', val, None, {'word': w})
            return ok(raw, 'mood', 'Настроение: {} из 5'.format(val), eid)
    if 'настроение' in t:
        v = find_number(t)
        if v and 1 <= v <= 5:
            eid = add_entry(conn, 'mood', v, None, {})
            return ok(raw, 'mood', 'Настроение: {:.0f} из 5'.format(v), eid)

    # доход
    if any(w in t for w in INCOME_WORDS):
        v = find_number(t)
        if v is None:
            return unknown(raw, 'Сколько? Например: «получил 12000»')
        eid = add_entry(conn, 'income', v, None, {})
        return ok(raw, 'income', 'Доход: {}'.format(money(v)), eid)

    # трата
    if any(v in t for v in SPEND_VERBS) or re.search(r'\b(за|на)\b', t) and find_number(t):
        v = find_number(t)
        if v is None:
            return unknown(raw, 'Сколько? Например: «потратил 350 на кофе»')
        note = re.sub(r'\d+(?:[.,]\d+)?', ' ', t)
        for w in NUM_WORDS:
            note = re.sub(r'(?<!\w)' + w + r'(?!\w)', ' ', note)
        note = clean_note(note, SPEND_VERBS + ('рублей', 'руб', 'р', 'на', 'за'))
        note = re.sub(r'^\s*(на|за)\s+', '', note)
        note = re.sub(r'\s+(на|за)\s+', ' ', note)
        note = re.sub(r'\s+', ' ', note).strip(' ,.-')
        cat = guess_category(t)
        eid = add_entry(conn, 'expense', v, note or None, {'category': cat})
        return ok(raw, 'expense',
                  'Расход: {}{} · {}'.format(money(v), ' · ' + note if note else '', cat), eid)

    # дело
    if any(w in t for w in TASK_WORDS):
        title = clean_note(t, TASK_WORDS)
        if not title:
            return unknown(raw, 'Что за дело? Например: «напомни купить молоко»')
        tid = add_task(conn, title.capitalize())
        eid = add_entry(conn, 'task', None, title, {'task_id': tid})
        return ok(raw, 'task', 'Дело: {}'.format(title.capitalize()), eid, task_id=tid)

    # «сделал ...» — закрыть дело
    if t.startswith('сделал') or t.startswith('готово'):
        title = clean_note(t, ('сделал', 'сделала', 'готово'))
        if title:
            row = conn.execute(
                'SELECT id FROM tasks WHERE done=0 AND lower(title) LIKE ? ORDER BY id DESC LIMIT 1',
                ('%' + title + '%',),
            ).fetchone()
            if row:
                close_task(conn, row['id'])
                return {'ok': True, 'heard': raw, 'kind': 'task_done',
                        'recorded': 'Дело закрыто: {}'.format(title),
                        'id': None, 'undo': False}

    # заметка
    if len(t) > 3:
        eid = add_entry(conn, 'note', None, raw, {})
        return ok(raw, 'note', 'Заметка: {}'.format(raw[:80]), eid)

    return unknown(raw)
