(function () {
  'use strict';

  var API = '/api/vyvod';
  var LS_STATE = 'vyvod.state.v1';
  var LS_QUEUE = 'vyvod.queue.v1';
  var LS_INSIGHT = 'vyvod.insight.v1';
  var WD = ['вс', 'пн', 'вт', 'ср', 'чт', 'пт', 'сб'];
  var KIND = {
    expense: 'Расход', income: 'Доход', sleep: 'Сон', water: 'Вода',
    mood: 'Настроение', task: 'Дело', contact: 'Контакт', note: 'Заметка'
  };

  var state = null;
  var insight = null;
  var lastUndo = null;
  var searchTimer = null;
  var insightSeq = 0;

  function $(id) { return document.getElementById(id); }

  function el(tag, cls, text) {
    var e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined && text !== null) e.textContent = text;
    return e;
  }

  function haptic(ms) {
    try {
      if (window.NativeBridge && typeof window.NativeBridge.haptic === 'function') {
        window.NativeBridge.haptic(ms);
        return;
      }
      if (navigator.vibrate) navigator.vibrate(ms);
    } catch (e) {}
  }

  function money(v) {
    var n = Math.round(Number(v) || 0);
    return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0') + '\u00a0₽';
  }

  function api(path, opts) {
    opts = opts || {};
    return fetch(API + path, {
      method: opts.method || 'GET',
      headers: opts.body ? { 'Content-Type': 'application/json' } : undefined,
      body: opts.body ? JSON.stringify(opts.body) : undefined
    }).then(function (r) {
      if (!r.ok) throw new Error('http ' + r.status);
      return r.json();
    });
  }

  function readLS(key) {
    try { return JSON.parse(localStorage.getItem(key) || 'null'); } catch (e) { return null; }
  }

  function writeLS(key, value) {
    try { localStorage.setItem(key, JSON.stringify(value)); } catch (e) {}
  }

  // ── сеть и офлайн ────────────────────────────────

  function setNet(offline, text) {
    var box = $('net');
    if (!offline) { box.hidden = true; return; }
    $('net-text').textContent = text || 'Не получилось связаться с сервером. Показываю то, что сохранил локально';
    box.hidden = false;
  }

  function queue(path, body) {
    var q = readLS(LS_QUEUE) || [];
    q.push({ path: path, body: body, ts: Date.now() });
    writeLS(LS_QUEUE, q);
  }

  function flushQueue() {
    var q = readLS(LS_QUEUE) || [];
    if (!q.length) return Promise.resolve();
    var item = q[0];
    return api(item.path, { method: 'POST', body: item.body })
      .then(function () {
        var rest = q.slice(1);
        writeLS(LS_QUEUE, rest);
        return flushQueue();
      })
      .catch(function () { setNet(true); });
  }

  function post(path, body) {
    return api(path, { method: 'POST', body: body }).catch(function (err) {
      queue(path, body);
      setNet(true);
      throw err;
    });
  }

  // ── состояние ─────────────────────────────────────

  function applyState(s) {
    state = s;
    writeLS(LS_STATE, s);
    $('date').textContent = formatDate(s.date);
    $('slot-title').textContent = s.slot === 'evening' ? 'Вечер' : 'Утро';

    var cur = s.anchors[s.slot];
    var btns = document.querySelectorAll('.mood');
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute('aria-pressed', cur && Number(btns[i].dataset.mood) === cur.mood ? 'true' : 'false');
    }
    $('anchor-state').textContent = cur ? 'Якорь стоит' : 'Одно касание';

    var m = s.anchors.morning, ev = s.anchors.evening;
    $('knot-m').className = 'knot m' + (m ? ' on' : '');
    $('knot-e').className = 'knot e' + (ev ? ' on' : '');

    renderStrip(s.strip);
    renderInsightButtons();
  }

  function formatDate(iso) {
    var p = (iso || '').split('-');
    if (p.length !== 3) return '';
    var d = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
    var months = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля',
                  'августа', 'сентября', 'октября', 'ноября', 'декабря'];
    return d.getDate() + ' ' + months[d.getMonth()] + ', ' + WD[d.getDay()];
  }

  function renderStrip(strip) {
    var box = $('strip');
    box.textContent = '';
    (strip || []).forEach(function (d) {
      var day = el('div', 'day');
      var dots = el('div', 'day-dots');
      dots.appendChild(el('span', 'dot' + (d.morning ? ' on' : '')));
      dots.appendChild(el('span', 'dot' + (d.evening ? ' on' : '')));
      day.appendChild(dots);
      var p = d.date.split('-');
      var dt = new Date(Number(p[0]), Number(p[1]) - 1, Number(p[2]));
      var label = el('span', 'day-label', WD[dt.getDay()]);
      day.appendChild(label);
      if (state && d.date === state.date) day.className = 'day is-today';
      box.appendChild(day);
    });
  }

  function placeTick() {
    var now = new Date();
    var pct = ((now.getHours() * 60 + now.getMinutes()) / 1440) * 100;
    $('tick').style.left = Math.max(0, Math.min(100, pct)) + '%';
  }

  // ── вывод дня ─────────────────────────────────────

  function renderInsight(i, opts) {
    insight = i;
    writeLS(LS_INSIGHT, i);
    $('skeleton').hidden = true;
    $('insight-text').hidden = false;
    $('insight-text').textContent = i.text || '';
    $('action-text').textContent = i.action || '';

    var why = $('why');
    why.textContent = '';
    (i.why || []).forEach(function (w) { why.appendChild(el('li', null, w)); });
    if (i.source) {
      why.appendChild(el('li', null, i.source === 'llm'
        ? 'Вывод сделала модель по твоим слепкам'
        : 'Вывод сделан по правилам без сети'));
    }

    if (opts && opts.enter) {
      $('insight').style.transition = 'opacity var(--t-enter) var(--ease), transform var(--t-enter) var(--ease)';
      $('insight').style.opacity = '0';
      $('insight').style.transform = 'translateY(8px)';
      requestAnimationFrame(function () {
        $('insight').style.opacity = '1';
        $('insight').style.transform = 'translateY(0)';
      });
    }
    renderInsightButtons();
  }

  function renderInsightButtons() {
    var hasAny = state ? state.has_any : true;
    var done = $('action-done');
    // пустое состояние: действие не показываем, ведём к первому касанию ниже
    $('start-hint').hidden = hasAny;
    $('action-row').hidden = !hasAny || !(insight && insight.action);
    $('action-buttons').hidden = !hasAny;
    done.className = 'action-done';
    if (!hasAny) { done.hidden = true; return; }
    if (insight && insight.action_status) {
      $('action-buttons').hidden = true;
      done.hidden = false;
      done.textContent = insight.action_status === 'done'
        ? 'Отмечено: сделал' : 'Отмечено: пропустил';
    } else {
      done.hidden = true;
    }
  }

  function loadInsight(force, silent) {
    var seq = ++insightSeq;
    if (silent) {
      $('refresh').textContent = 'Обновляю';
      $('refresh').disabled = true;
    }
    if (!silent) {
      $('skeleton').hidden = false;
      $('insight-text').hidden = true;
      $('action-row').hidden = true;
    }
    return api('/insight' + (force ? '?force=1' : ''))
      .then(function (i) {
        if (seq !== insightSeq) return;
        $('refresh').textContent = 'Обновить';
        $('refresh').disabled = false;
        setNet(false);
        renderInsight(i, { enter: !silent });
      })
      .catch(function () {
        if (seq !== insightSeq) return;
        $('refresh').textContent = 'Обновить';
        $('refresh').disabled = false;
        var cached = readLS(LS_INSIGHT);
        if (cached) renderInsight(cached, { enter: false });
        else {
          $('skeleton').hidden = true;
          $('insight-text').hidden = false;
          $('insight-text').textContent = 'Вывод появится, когда появится связь с сервером';
        }
        setNet(true);
      });
  }

  // ── якорь ─────────────────────────────────────────

  function setAnchor(mood) {
    var slot = state ? state.slot : 'morning';
    var btns = document.querySelectorAll('.mood');
    for (var i = 0; i < btns.length; i++) {
      btns[i].setAttribute('aria-pressed', Number(btns[i].dataset.mood) === mood ? 'true' : 'false');
    }
    $('anchor-state').textContent = 'Якорь поставлен';
    $('anchor-note').hidden = false;
    $('anchor-note').textContent = 'Якорь поставлен';
    haptic(12);

    post('/anchor', { slot: slot, mood: mood })
      .then(function (r) {
        setNet(false);
        applyState(r.state);
        return loadInsight(true, true);
      })
      .catch(function () {
        $('anchor-note').textContent = 'Якорь сохранён локально, отправлю при связи';
      });
  }

  // ── голос ─────────────────────────────────────────

  function nativeVoice() {
    return !!(window.NativeBridge && typeof window.NativeBridge.voiceStart === 'function');
  }

  function setListening(on) {
    $('mic').setAttribute('data-listening', on ? 'true' : 'false');
    $('voice-hint').textContent = on ? 'Слушаю' : 'Скажи, что записать';
  }

  function startVoice() {
    if (!nativeVoice()) { $('say').focus(); return; }
    setListening(true);
    try { window.NativeBridge.voiceStart(); } catch (e) { setListening(false); }
  }

  window.__vyvodVoice = function (text) {
    setListening(false);
    if (!text) { $('voice-hint').textContent = 'Не расслышал. Напиши текстом'; return; }
    submitText(text);
  };

  window.__vyvodVoiceError = function (msg) {
    setListening(false);
    $('voice-hint').textContent = msg || 'Не расслышал. Напиши текстом';
  };

  function submitText(text) {
    var clean = (text || '').trim();
    if (!clean) return;
    $('say').value = '';
    return post('/voice', { text: clean })
      .then(function (r) {
        setNet(false);
        renderHeard(r);
        if (r.state) applyState(r.state);
        return loadInsight(true, true);
      })
      .catch(function () {
        renderHeard({ heard: clean, recorded: 'Сохранено локально, отправлю при связи', undo: null });
      });
  }

  function renderHeard(r) {
    $('heard').hidden = false;
    $('heard-text').textContent = r.heard || '—';
    $('recorded-text').textContent = r.recorded || '—';
    var items = $('heard-items');
    items.textContent = '';
    if (r.items && r.items.length) {
      r.items.forEach(function (t) { items.appendChild(el('li', null, t)); });
      items.hidden = false;
    } else {
      items.hidden = true;
    }
    lastUndo = r.undo || null;
    $('undo').hidden = !lastUndo;
  }

  function undoLast() {
    if (!lastUndo) return;
    var u = lastUndo;
    lastUndo = null;
    $('undo').hidden = true;
    post('/undo', { type: u.type, id: u.id })
      .then(function (r) {
        $('recorded-text').textContent = 'Отменено';
        if (r.state) applyState(r.state);
        return loadInsight(true, true);
      })
      .catch(function () { $('recorded-text').textContent = 'Отменить не получилось, нет связи'; });
  }

  // ── архив ─────────────────────────────────────────

  function entryLine(it) {
    var parts = [KIND[it.kind] || it.kind];
    if (it.kind === 'expense' || it.kind === 'income') parts.push(money(it.value));
    else if (it.kind === 'sleep') parts.push(String(it.value).replace('.0', '') + ' ч');
    else if (it.kind === 'water') parts.push(Math.round(it.value) + ' мл');
    else if (it.kind === 'mood') parts.push(String(Math.round(it.value)) + ' из 5');
    if (it.text) parts.push(it.text);
    return parts.join(' · ');
  }

  function renderResults(items) {
    var box = $('results');
    box.textContent = '';
    $('archive-empty').hidden = !!(items && items.length);
    (items || []).forEach(function (it) {
      var li = el('li');
      var main = el('span', 'kind');
      if (it.type === 'entry') main.textContent = entryLine(it);
      else if (it.type === 'person') main.textContent = 'Человек · ' + it.text;
      else main.textContent = 'Дело · ' + it.text + (it.done ? ' (закрыто)' : '');
      li.appendChild(main);
      var meta = it.date ? it.date.slice(5).replace('-', '.') : '';
      li.appendChild(el('span', 'meta', meta));
      box.appendChild(li);
    });
  }

  function runSearch(q) {
    return api('/search?q=' + encodeURIComponent(q || ''))
      .then(function (r) { renderResults(r.items); })
      .catch(function () { setNet(true); });
  }

  // ── настройки ─────────────────────────────────────

  function fillSettings(s) {
    $('s-name').value = (s && s.name) || '';
    $('s-goal').value = (s && s.goal) || '';
    $('s-hour').value = (s && s.evening_hour) || 21;
  }

  function saveSettings(ev) {
    ev.preventDefault();
    var body = { name: $('s-name').value, goal: $('s-goal').value, evening_hour: $('s-hour').value };
    post('/settings', body).then(function (r) {
      setNet(false);
      fillSettings(r.settings);
      if (r.state) applyState(r.state);
      $('settings-hint').textContent = 'Сохранено';
      return loadInsight(true, true);
    }).catch(function () { $('settings-hint').textContent = 'Нет связи, сохранил локально'; });
  }

  // ── вкладки ───────────────────────────────────────

  function showView(name) {
    ['now', 'archive', 'settings'].forEach(function (v) {
      $('view-' + v).hidden = v !== name;
    });
    var tabs = document.querySelectorAll('.tab');
    for (var i = 0; i < tabs.length; i++) {
      if (tabs[i].dataset.view === name) tabs[i].setAttribute('aria-current', 'page');
      else tabs[i].removeAttribute('aria-current');
    }
    if (name === 'archive') runSearch($('q').value);
    if (name === 'settings') {
      api('/settings').then(fillSettings).catch(function () {
        if (state) fillSettings(state.settings);
      });
    }
    window.scrollTo(0, 0);
  }

  // ── старт ─────────────────────────────────────────

  function init() {
    placeTick();
    setInterval(placeTick, 60000);

    if (nativeVoice()) $('voice-hint').textContent = 'Скажи, что записать';

    document.querySelectorAll('.tab').forEach(function (t) {
      t.addEventListener('click', function () { showView(t.dataset.view); });
    });

    document.querySelectorAll('.mood').forEach(function (b) {
      b.addEventListener('click', function () { setAnchor(Number(b.dataset.mood)); });
    });

    $('mic').addEventListener('click', startVoice);
    $('say-form').addEventListener('submit', function (ev) {
      ev.preventDefault();
      submitText($('say').value);
    });
    $('undo').addEventListener('click', undoLast);

    $('why-toggle').addEventListener('click', function () {
      var open = $('why').hidden;
      $('why').hidden = !open;
      $('why-toggle').setAttribute('aria-expanded', open ? 'true' : 'false');
    });

    $('refresh').addEventListener('click', function () { loadInsight(true, false); });

    $('act-done').addEventListener('click', function () { markAction('done'); });
    $('act-skip').addEventListener('click', function () { markAction('skipped'); });

    $('search-form').addEventListener('submit', function (ev) { ev.preventDefault(); runSearch($('q').value); });
    $('q').addEventListener('input', function () {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(function () { runSearch($('q').value); }, 250);
    });

    $('settings-form').addEventListener('submit', saveSettings);

    $('net-retry').addEventListener('click', function () {
      flushQueue().then(function () { return loadState(); }).then(function () { return loadInsight(false, true); });
    });

    window.addEventListener('online', function () {
      flushQueue().then(loadState).then(function () { setNet(false); });
    });
    window.addEventListener('offline', function () { setNet(true, 'Офлайн. Записи копятся и уйдут при связи'); });

    var cached = readLS(LS_STATE);
    if (cached) applyState(cached);
    var cachedInsight = readLS(LS_INSIGHT);
    if (cachedInsight) renderInsight(cachedInsight, { enter: false });

    loadState().then(function () { return loadInsight(false, false); });
  }

  function loadState() {
    return api('/state')
      .then(function (s) { setNet(false); applyState(s); })
      .catch(function () { setNet(true); });
  }

  function markAction(status) {
    if (!insight || !insight.action_id) return;
    post('/action', { id: insight.action_id, status: status })
      .then(function () {
        insight.action_status = status;
        renderInsightButtons();
        haptic(10);
      })
      .catch(function () {
        var done = $('action-done');
        done.className = 'action-done is-error';
        done.hidden = false;
        done.textContent = 'Нет связи';
      });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
