# Вывод — публичный код

«Вывод» — личное приложение-ритуал: один тап-якорь настроения утром и вечером,
вывод дня (1–2 предложения) + одно действие + «Почему?».
Табы: **Сейчас · Архив · Настройки**. Вкладки «Люди/Друзья» нет — люди лежат в базе.

- Веб-приложение: `https://win-v76qc2g60q1.tail21e0c2.ts.net/vyvod/`
- APK: `https://win-v76qc2g60q1.tail21e0c2.ts.net/static/lifeos-vyvod-1.0.0.apk` (`net.lifeos.vyvod`, 1.0.0)
- Исследование: `docs/RESEARCH.md` · концепты: `docs/CONCEPTS.md` · дизайн: `docs/DESIGN.md`

## Структура

```
server/     FastAPI + SQLite (server.py, db.py, parser.py, insight.py, static/)
apk/        Android-обёртка (WebView + нативный микрофон + гаптика)
docs/       RESEARCH.md, CONCEPTS.md, DESIGN.md
```

## Запуск локально

```bash
cd server
pip install fastapi uvicorn httpx
python server.py            # http://127.0.0.1:8147/vyvod/
```

База `data.db` создаётся при первом запуске. Для ИИ-вывода (`source=llm`)
нужен `ROUTERAI_API_KEY` в `.env` рядом с `server.py` или в `R:\life-os\.env`
(модель по умолчанию `deepseek/deepseek-v4.1-flash-1214`); без ключа работает
слой правил (`source=rules`).

## Сборка APK

```bash
cd apk
GRADLE_USER_HOME=R:/Android/gradle-home R:/Android/gradle/current/bin/gradle.bat --offline assembleDebug
```

`apk/local.properties` (`sdk.dir`) в репозиторий не входит — создаётся на месте.
В `WidgetConfig.kt` — `APP_URL`, должен указывать на `/vyvod/`.

## Что НЕ входит в публичный репозиторий

- базы данных пользователей (`data.db`, `*.db`), логи (`logs/`), `.env` и ключи;
- сборки (`build/`, `.gradle/`), `local.properties`.

Это закрыто в `.gitignore`. **Не коммитьте реальные данные и секреты.**

## Лицензия

Код — GPL-3.0-or-later (см. `LICENSE`): форкайте и меняйте, производные — под той же лицензией.
