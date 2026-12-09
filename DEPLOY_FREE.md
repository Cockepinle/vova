# Бесплатный деплой PakLine

Для обновления уже опубликованного сайта используйте [порядок выпуска и отката](RELEASE_UPDATE.md).

## Схема

- Django-сайт: Vercel.
- База данных: Neon PostgreSQL или Supabase PostgreSQL.
- Фото и файлы: Cloudinary.
- Почта: SMTP через переменные окружения.

## 1. База данных

1. Зарегистрируйтесь на https://neon.tech или https://supabase.com.
2. Создайте PostgreSQL database.
3. Скопируйте connection string в формате `postgres://...`.
4. На Vercel добавьте его как `DATABASE_URL`.

## 2. Фото товаров

Для чтения ранее загруженных публичных файлов задайте
`LEGACY_CLOUDINARY_CLOUD_NAME=bsj6x530`. Эта настройка не требует ключей и секретов.
Оригинальные ключи вида `media/categories/имя.png` остаются в БД. Локальное
хранилище использует существующую копию из `MEDIA_ROOT`, а при её отсутствии
формирует публичный URL прежнего облака. При переносе перенесите локальную папку
медиа с сохранением относительных путей и задайте на новом сервере
`LEGACY_CLOUDINARY_CLOUD_NAME`, `MEDIA_ROOT` и `MEDIA_URL`.

1. Откройте имеющееся окружение продукта в [Cloudinary Console](https://console.cloudinary.com/). Для нового сайта создайте окружение продукта.
2. В **Settings → API Keys** выберите активный серверный ключ с правом загрузки. Скопируйте connection URL в формате `cloudinary://<api_key>:<api_secret>@<cloud_name>`.
3. В **Vercel → Project → Settings → Environment Variables** добавьте `CLOUDINARY_URL` для Production. В Preview укажите ключ тестового окружения.
4. Если для новых загрузок выбран другой `cloud_name`, приложение использует для него префикс `media/current/`. Ранее сохранённые ключи `media/…` продолжают открываться из `LEGACY_CLOUDINARY_CLOUD_NAME`. Для загрузок в прежнее облако используется прежний префикс `media/`.

Задайте отдельный `CLOUDINARY_URL` для каждого окружения Vercel. После изменения
переменной выполните новый деплой. Команда сборки Vercel и скрипт
`build_files.sh` проверяют наличие настройки и формат строки подключения.
Эта проверка не авторизуется у провайдера. Уберите прежние раздельные
`CLOUDINARY_CLOUD_NAME`, `CLOUDINARY_API_KEY` и `CLOUDINARY_API_SECRET` из настроек
этого приложения. В Preview проверьте также значения, заданные для конкретной
ветки. После деплоя загрузите небольшой PNG в CMS через «Общие медиа», откройте
HTTPS-ссылку файла и проверьте выбор этого изображения в форме категории.
Проверьте также загрузку с компьютера в форме категории. При отказе сверьте
статус API-ключа, права Upload API для используемого префикса и окружение
продукта в Cloudinary. Runtime Logs показывают тип ошибки провайдера без ключей.
CMS отправляет каждый файл отдельным multipart-запросом и оставляет неудачные файлы для повторной попытки. Лимит CMS на Vercel составляет 4 МБ на файл. Стандартный лимит Vercel в 4,5 МБ
относится ко всему запросу, включая поля формы. На сервере с постоянным диском
лимит CMS также составляет 4 МБ на файл. Лимит веб-сервера должен учитывать весь multipart-запрос.

Настройка Cloudinary применяется к новым загрузкам через Django `STORAGES`.
Существующие локальные записи сохраняют адреса через `MEDIA_URL`. При переходе
на Vercel отдельно перенесите локальные файлы, если для этих адресов нет
публичного файлового сервера. Скопируйте уцелевшие файлы из `MEDIA_ROOT` на
постоянный публичный HTTPS-сервер с сохранением относительных путей и задайте его
базовый адрес через `MEDIA_URL`. Старые ссылки `/media/<путь>` будут
перенаправляться на этот сервер. Новые загрузки продолжат идти в Cloudinary.
Если исходник утрачен, загрузите замену в существующую запись медиатеки,
чтобы сохранить её связи с товарами и страницами.

На сервере с постоянным диском можно оставить файловое хранилище, задать
`MEDIA_ROOT` для каталога на постоянном томе и `MEDIA_URL` для его публичного
адреса. При `DEBUG=0` этот адрес обслуживает веб-сервер или CDN. Django
раздаёт локальные файлы по `MEDIA_URL` в режиме разработки. У Django должны
быть права записи, у веб-сервера права чтения. Сопоставьте префикс URL с тем же
каталогом и проверьте HTTP-ответ оригинала и миниатюру после повторного деплоя.

## 3. Vercel

1. Загрузите проект в GitHub.
2. На https://vercel.com нажмите `Add New Project`.
3. Выберите репозиторий сайта.
4. В `Environment Variables` добавьте:
   - `DEBUG=False`
   - `SECRET_KEY`
   - `ALLOWED_HOSTS=ваш-домен.vercel.app`
   - `CSRF_TRUSTED_ORIGINS=https://ваш-домен.vercel.app`
   - `DATABASE_URL`
   - `CLOUDINARY_URL`
   - Переменные почты по [инструкции переключения на Timeweb](#почта-timeweb).
5. Выберите **Django** в Framework Preset. До первой сборки подготовьте схему по шагам ниже.

## 4. Миграции

Перед первой сборкой новой базы задайте `DJANGO_SKIP_DOTENV=1` и передайте
через окружение `SECRET_KEY` и прямой PostgreSQL URI как `DATABASE_URL`.
Для существующих данных сначала выполните [порядок выпуска и резервного копирования](RELEASE_UPDATE.md).

```bash
python -m pip install -r requirements.txt
python manage.py release_migrate
python manage.py release_migrate --apply
python manage.py release_migrate --verify
python manage.py createsuperuser
```

После проверки схемы запустите сборку Vercel. Для Preview используйте отдельную
подготовленную базу, тестовое хранилище и отдельные настройки почты.

Последние миграции синхронизируют рассчитанные розничные цены и отключают
онлайн-оплату и способы доставки, кроме самовывоза. Миграции сохраняют товары,
заказы, аккаунты и данные корзин; перед запуском сделайте резервную копию базы.

После этого панель управления будет работать с серверной базой.

При выпуске версии с миграцией `0045_product_attribute_exclusions` запустите `python manage.py release_migrate --apply` и `python manage.py release_migrate --verify` до сборки Vercel. Миграция создаёт таблицу для исключений полей в отдельных товарах.

После деплоя загрузите в медиатеку несколько файлов JPEG, PNG, WebP, GIF или ICO, найдите их по исходным именам и привяжите один к тестовому товару. Проверьте миниатюру и публичную карточку. После следующего развёртывания снова откройте тот же HTTPS-адрес и карточку.

## 5. API

Для живых данных из базы добавлены endpoints:

- `/api/categories/` — категории.
- `/api/products/` — товары.
- `/api/products/?category=slug` — товары категории.
- `/api/products/?hits=1` — хиты продаж.
- `/api/products/?q=поиск` — поиск.
- `/api/cart/` — текущая корзина пользователя или гостя.
- `/api/management/orders/` — список заказов для сотрудника.
- `/api/management/orders/<id>/` — заказ с составом для сотрудника/CRM.

API заказов доступно только авторизованным сотрудникам.

## Почта Timeweb

Профиль `EMAIL_PROVIDER=timeweb` читает все параметры SMTP из окружения процесса.
Профиль `EMAIL_PROVIDER=legacy` использует прежние переменные SMTP. Добавляйте
следующие значения только для окружения, в котором проверяете Timeweb.

| Переменная | Значение |
|---|---|
| `EMAIL_PROVIDER` | `timeweb` |
| `TIMEWEB_EMAIL_HOST` | `smtp.timeweb.ru` |
| `TIMEWEB_EMAIL_PORT` | `465` |
| `TIMEWEB_EMAIL_USE_SSL` | `True` |
| `TIMEWEB_EMAIL_USE_TLS` | `False` |
| `TIMEWEB_EMAIL_HOST_USER` | `info@ooo579.ru` |
| `TIMEWEB_EMAIL_HOST_PASSWORD` | Пароль почтового ящика |
| `TIMEWEB_EMAIL_DEFAULT_FROM_EMAIL` | `info@ooo579.ru` |
| `TIMEWEB_EMAIL_MANAGER_EMAIL` | `info@ooo579.ru` |
| `TIMEWEB_EMAIL_TIMEOUT` | `10` |

### Локальная проверка на Windows

1. Откройте PowerShell в папке проекта. Используйте тот же интерпретатор Python,
   которым запускаете Django.
2. Выполните блок в отдельном окне PowerShell. Введите пароль в скрытом
   приглашении. Переменные действуют в этом окне и дочерних процессах.

```powershell
$env:TIMEWEB_EMAIL_HOST = 'smtp.timeweb.ru'
$env:TIMEWEB_EMAIL_PORT = '465'
$env:TIMEWEB_EMAIL_USE_SSL = 'True'
$env:TIMEWEB_EMAIL_USE_TLS = 'False'
$env:TIMEWEB_EMAIL_HOST_USER = 'info@ooo579.ru'
$env:TIMEWEB_EMAIL_DEFAULT_FROM_EMAIL = 'info@ooo579.ru'
$env:TIMEWEB_EMAIL_MANAGER_EMAIL = 'info@ooo579.ru'
$env:TIMEWEB_EMAIL_TIMEOUT = '10'
$mailPassword = Read-Host 'Пароль ящика info@ooo579.ru' -AsSecureString
$mailPasswordPtr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($mailPassword)
try {
    $env:TIMEWEB_EMAIL_HOST_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($mailPasswordPtr)
    $env:EMAIL_PROVIDER = 'timeweb'
    py manage.py verify_timeweb_mail
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($mailPasswordPtr)
    $mailPassword.Dispose()
    Remove-Item Env:\TIMEWEB_EMAIL_HOST_PASSWORD, Env:\EMAIL_PROVIDER -ErrorAction SilentlyContinue
}
```

3. Проверьте «Входящие» и «Спам» корпоративного ящика. Успешный ответ SMTP
   означает приём сообщения сервером. Получение письма проверяется отдельно.
   Для локальной проверки через сайт в том же блоке можно запустить
   `py manage.py runserver` с отдельной тестовой базой, на которой применены миграции.

### Переключение Vercel

1. Сохраните сведения о действующем Production-деплое и прежние переменные
   `EMAIL_*`, `DEFAULT_FROM_EMAIL`, `SERVER_EMAIL` и `MANAGER_EMAIL`.
   Оставьте Production на действующем профиле до проверки Preview.
2. В проекте откройте **Settings → Environment Variables**. Создайте
   `TIMEWEB_EMAIL_HOST_PASSWORD` для **Preview**, ограничьте переменную тестовой
   веткой и включите **Sensitive**. Вставьте пароль в поле **Value**.
   Добавьте остальные переменные из таблицы для того же окружения и ветки.
3. Подключите отдельную тестовую базу Preview и примените миграции по инструкции
   выпуска проекта. Создайте Preview-деплой из коммита с кодом Timeweb.
   В Build Logs сверьте `Deployment commit`, `Mail provider: timeweb`,
   `Corporate sender: yes` и `Corporate manager recipient: yes`. Затем проверьте получение письма
   при подтверждении регистрации, восстановлении пароля и смене email на
   контролируемом тестовом адресе. Создайте по одному тестовому заказу с каждым
   способом оплаты и одну заявку на КП. Убедитесь, что все три уведомления
   менеджера получены на `info@ooo579.ru`. Тестовые заявки пометьте в комментарии.
4. После проверки добавьте все переменные из таблицы отдельно для **Production**.
   Пароль `TIMEWEB_EMAIL_HOST_PASSWORD` отметьте как **Sensitive**. Подготовьте схему Production по инструкции выпуска
   проекта и разверните проверенный коммит в Production. Повторно сверьте
   почтовый профиль и ревизию в Build Logs. Отправьте одну контрольную заявку
   и проверьте её в панели управления и во входящих Timeweb.
5. Если переключение не прошло, верните `EMAIL_PROVIDER=legacy` в Production
   и пересоберите приложение с прежними параметрами SMTP либо верните стабильный
   Production-деплой. Сохраните прежние переменные до подтверждения доставки.

### Постоянный сервер

Передайте переменные из таблицы через менеджер секретов в окружение процесса Django.
Веб-серверу укажите отдельные каталоги `staticfiles` и публичных медиа. Для SMTP
требуется исходящий TCP на порт 465.
При использовании обратного прокси задайте в `MAIL_TRUSTED_PROXY_IPS` адреса
непосредственных доверенных прокси и настройте их на перезапись `X-Real-IP`
фактическим IP клиента. На Vercel используется `X-Vercel-Forwarded-For`.

Публичные формы ограничены за 15 минут. Для кодов действует до 4 запросов
на получателя и до 12 на IP, для заявок действует до 8 на IP. Уведомления
менеджеру отправляются после фиксации данных. При сбое SMTP заказ или заявка
доступны в панели, а в серверном логе появляется сообщение об ошибке отправки.

[Настройки SMTP Timeweb](https://timeweb.com/ru/docs/pochta/osnovnye-voprosy-po-rabote-s-pochtoj/osnovnye-nastrojki-pochtovyh-klientov/) ·
[Лимиты Timeweb](https://timeweb.com/ru/docs/pochta/ogranicheniya-pochty/) ·
[Секретные переменные Vercel](https://vercel.com/docs/environment-variables/sensitive-environment-variables) ·
[SMTP на Vercel](https://vercel.com/kb/guide/serverless-functions-and-smtp).
