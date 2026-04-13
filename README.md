# GBC Analytics Dashboard

Мини-дашборд аналитики заказов для тестового задания AI Tools Specialist.

## Стек
- **RetailCRM** — источник заказов
- **Supabase** — база данных
- **Vercel** — хостинг дашборда
- **Telegram Bot** — алерты для заказов > 50 000 ₸
- **Chart.js** — визуализация

## Структура проекта
```
Arsen/
├── mock_orders.json              # 50 тестовых заказов
├── supabase_schema.sql           # SQL для создания таблицы
├── scripts/
│   ├── 1_import_to_retailcrm.py # Загрузка заказов в RetailCRM
│   └── 2_sync_to_supabase.py    # Синхронизация RetailCRM → Supabase
├── public/
│   └── index.html               # Дашборд (Chart.js + Supabase JS)
├── vercel.json                  # Конфиг деплоя
├── requirements.txt
└── .env                         # Секреты (не в git)
```

## Быстрый старт

### 1. Установка зависимостей
```bash
pip install -r requirements.txt
```

### 2. Настройка Supabase
Запустить `supabase_schema.sql` в SQL Editor Supabase-проекта.

### 3. Заполнить `.env`
```
RETAILCRM_URL=https://YOURSTORE.retailcrm.ru
RETAILCRM_API_KEY=...
SUPABASE_URL=https://kxohizknjmmjitynopwz.supabase.co
SUPABASE_KEY=...
TELEGRAM_BOT_TOKEN=...
TELEGRAM_CHAT_ID=...
```

### 4. Импорт заказов в RetailCRM
```bash
python scripts/1_import_to_retailcrm.py
```

### 5. Синхронизация в Supabase
```bash
python scripts/2_sync_to_supabase.py
```

### 6. Деплой дашборда на Vercel
```bash
npx vercel --prod
```

## Промпты, использованные с Claude Code

1. *"Прочитай этот github [ссылка] и объясни задание"*
2. *"Создай проект в папке Arsen с файлами для всех 5 шагов задания"*
3. *"Напиши скрипт импорта 50 заказов в RetailCRM API v5"*
4. *"Напиши скрипт sync RetailCRM → Supabase с upsert по retailcrm_id"*
5. *"Создай дашборд index.html с Chart.js читающий данные из Supabase"*

## Трудности и решения

| Проблема | Решение |
|----------|---------|
| RetailCRM rate limit на free-плане | Добавил `time.sleep(0.3)` между запросами |
| Supabase RLS блокирует SELECT | Создал Policy `Public read` для анонимного доступа |
| Vercel не видит папку public | Добавил `vercel.json` с `outputDirectory: "public"` |
| RetailCRM не поддерживает webhooks | Заменил на polling `/api/v5/orders/history` с `sinceId` — бот опрашивает API каждые 2 минуты и реагирует только на новые заказы |

## Как работает polling

Вместо webhook бот сам опрашивает RetailCRM каждые `POLL_INTERVAL` секунд (по умолчанию 120):

1. Запрашивает `GET /api/v5/orders/history?filter[sinceId]=<last_id>`
2. Находит записи с `field == "id"` — это события создания нового заказа
3. Если сумма `>= ALERT_THRESHOLD` — отправляет алерт всем подписчикам
4. Сохраняет последний `sinceId` в файл `/app/since_id.txt`

### Дополнительные env-переменные
```
POLL_INTERVAL=120   # как часто опрашивать RetailCRM (секунды)
```
# telegrambot
