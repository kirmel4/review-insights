# Review Insights

Сервис собирает публичные отзывы организации на Яндекс Картах и превращает их в отчёт: темы, дословные цитаты, рекомендации. Большой массив анализируется порциями; завершённые полные отчёты можно сравнить. В сравнении учитываются только темы выбранного филиала; близкие темы с разными названиями пока отображаются отдельно. Доступ к отчётам разделён по аккаунтам.

**Демо:** https://desktop-j1kukji.tail7b77b7.ts.net/ — откройте ссылку и создайте аккаунт. Сервис работает, пока компьютер автора и Tailscale Funnel включены.

## Команда

| Участник | GitHub |
| --- | --- |
| Свечникова Елизавета Константиновна | LizaSvechnikova |
| Мелихов Кирилл Олегович | kirmel4 |
| Василенко Демид Викторович | dvvasilenko |

## Как работает анализ

1. Пользователь вставляет ссылку на карточку организации. Код проверяет адрес и загружает страницы отзывов по HTTP; при ошибке загрузки или разметки пробует Playwright.
2. Быстрый режим собирает до 35 отзывов и анализирует до 20. «Большой массив» собирает до 1000 доступных отзывов и обрабатывает их порциями до 50, сохраняя завершённые части.
3. Модель **OpenAI GPT-6.1 Terra** через **Codex CLI** группирует отзывы по смыслу и пишет выводы. Она нужна, чтобы распознать одну тему в разных формулировках. Обычный код проверяет ID, ссылки, дословность цитат и учёт каждого выбранного отзыва. Для новых отчётов используется уровень рассуждения `low`.

По умолчанию вызовы модели идут через вход владельца установки в Codex CLI. Прямой OpenAI API доступен при `LLM_PROVIDER=openai` и `OPENAI_API_KEY`; ему нужен отдельный API-баланс. Публичный экземпляр работает через Codex CLI.

## Запуск через Docker

Нужны Docker Engine с Compose v2 и доступ к Codex через ChatGPT. Вход владельца проекта в образ не включён.

```sh
git clone https://github.com/kirmel4/review-insights.git
cd review-insights
docker compose build
docker compose run --rm --no-deps app codex login --device-auth
docker compose run --rm --no-deps app python -m scripts.check_llm
docker compose up -d
```

Откройте http://127.0.0.1:8503/ и создайте аккаунт. Данные и вход Codex хранятся в отдельных Docker-томах и сохраняются после `docker compose down`. Проверка модели расходует квоту владельца. Настройки без секретов приведены в [.env.example](.env.example); при необходимости скопируйте его в `.env` перед запуском. Docker Compose читает `.env` автоматически.

## Локальный запуск на Windows

Нужны Node.js, npm, uv, Codex CLI и вход `codex login`. Из каталога проекта в PowerShell:

```powershell
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
$env:PLAYWRIGHT_BROWSERS_PATH = "0"
uv run --python 3.12 --no-project --with-requirements requirements.txt python -m playwright install chromium
codex login
uv run --python 3.12 --no-project --with-requirements requirements.txt python -m review_insights.web
```

Откройте http://127.0.0.1:8502/. Для внешнего доступа на компьютере автора запущен Tailscale Funnel:

```powershell
tailscale funnel --bg 8502
tailscale funnel status
```

Для открытия публичной ссылки Tailscale не требуется. После перезагрузки проверьте сервер и Funnel. Подробности — в [инструкции доступа](docs/PUBLIC_ACCESS.md).

## Проверки и ограничения

```sh
docker compose run --rm --no-deps app python -m pytest -q
```

Сборка Docker и тесты проверяются в [GitHub Actions](https://github.com/kirmel4/review-insights/actions). Локально прошли 146 тестов. Реальная сквозная проверка: 20 собранных отзывов, 20 проанализированных, 9 тем и 21 проверенная цитата; методика и другие замеры — в [экспериментах](docs/EVALUATION.md). На нейтральных ID отдельный этап сводки дал тот же F1=1,00, но занял 69,4 с вместо 37,4 с у одного вызова; [методика](docs/AGENT_ARCHITECTURE_EXPERIMENT.md).

На синтетическом наборе с нейтральными ID обе модели верно сгруппировали все 24 пары отзывов:

| Модель | Pairwise F1 | Время анализа и проверки |
| --- | ---: | ---: |
| GPT-6.1 Sol | 1,000 | 58,3 с |
| GPT-6.1 Terra | 1,000 | 37,4 с |

Сохранённые ответы и методика — в [сравнении моделей](docs/EVALUATION.md). Пересчитать метрики без вызова модели: `python -m scripts.evaluate_blind_models`.

Яндекс может ограничить доступ к страницам или показать лишь часть отзывов. Отчёт относится к собранной выборке; проверка цитат не доказывает правдивость отзывов или полноту тем. Исходные отзывы и отчёты остаются в локальном `artifacts/`, исключённом из Git.
