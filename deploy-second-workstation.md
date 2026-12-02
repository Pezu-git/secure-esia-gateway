# Развёртывание Secure ESIA Gateway и сборка Windows-клиента

Инструкция рассчитана на Windows x64 и виртуальную машину Debian 13 с сетью VirtualBox NAT. Сервер и новый клиент собирайте из коммита `5d4018fbb99319223c3e7db31483dc1c60c3ac11`. Для запуска с существующим журналом нужен `secure-gateway-demo.dump` с исходного демонстрационного стенда. Для проверки открытия ранее зашифрованных профилей нужны соответствующие ключи хранилища, а для повторного импорта того же OID — ещё и прежний ключ индекса.

Для копирования файлов и проверки HTTPS на Windows подготовьте OpenSSH с командой `scp` и `curl.exe`. Для запуска из исходников и сборки дополнительно нужны Git и Python 3.11 или 3.13 x64 с командой `py`. Готовый Windows-комплект запускается без отдельной установки Python. Для приватного репозитория используйте свой доступ к GitHub. Все команды Linux выполняйте под обычным пользователем Debian с правом `sudo`.

## 1. Сеть VirtualBox

В настройках сетевого адаптера Debian-ВМ выберите режим NAT. В «Пробросе портов» добавьте две записи:

| Назначение | Протокол | IP хоста | Порт хоста | IP гостя | Порт гостя |
|---|---|---|---:|---|---:|
| SSH и копирование файлов | TCP | `127.0.0.1` | `2222` | Пусто | `22` |
| HTTPS API | TCP | `127.0.0.1` | `8443` | Пусто | `8443` |

Адрес `https://127.0.0.1:8443` на Windows ведёт через проброс на Nginx в Debian. Для данного маршрута настройка DNS и доступ к API из внешней сети не требуются.

## 2. Debian, исходники и база PostgreSQL

На Debian выполните:

```bash
sudo apt update
sudo apt install git python3-venv postgresql postgresql-client nginx openssl curl openssh-server
sudo systemctl enable --now postgresql ssh

cd ~
git clone https://github.com/Pezu-git/secure-esia-gateway.git
cd secure-esia-gateway
git checkout --detach 5d4018fbb99319223c3e7db31483dc1c60c3ac11
git rev-parse HEAD

python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pip check
```

Создайте пользователя PostgreSQL и пустую базу. Для роли `gateway_app` задайте новый пароль PostgreSQL. Он используется сервером при подключении к базе.

```bash
sudo -u postgres createuser --login --no-superuser --no-createdb \
  --no-createrole --pwprompt gateway_app
sudo -u postgres createdb --template=template0 --owner=gateway_app secure_gateway
psql -h 127.0.0.1 -p 5432 -U gateway_app -d secure_gateway -W \
  -c 'SELECT current_database(), current_user;'

install -m 600 .env.example .env
.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))'
```

Заполните `.env` в корне проекта. Оставьте `DB_HOST=127.0.0.1`, `DB_PORT=5432`, `DB_NAME=secure_gateway` и `DB_USER=gateway_app`. Запишите пароль роли в `DB_PASSWORD`, а случайное значение из последней команды — в `JWT_SECRET`. Вводите эти значения в редакторе.

## 3. Восстановление дампа

Если дамп лежит на Windows, скопируйте его в домашний каталог пользователя Debian. Подставьте имя пользователя и реальный путь. Для команд PowerShell в инструкции используется одна Windows-сессия. Задайте порт SSH по фактическому пробросу VirtualBox. В примере указан `2222`. Если для этой ВМ настроен `2224`, укажите `2224`. В новой сессии повторно задайте `$DebianUser` и `$SshPort`.

```powershell
$DebianUser = 'имя_пользователя_Debian'
$SshPort = 2222
$DumpPath = 'C:\путь\к\secure-gateway-demo.dump'
scp -P $SshPort $DumpPath "${DebianUser}@127.0.0.1:secure-gateway-demo.dump"
```

На Debian из корня проекта проверьте оглавление архива. В его заголовке указаны версия исходного сервера и версия `pg_dump`. Для данной процедуры используйте сервер и инструменты PostgreSQL той же основной версии, что на источнике, или более новые.

```bash
cd ~/secure-esia-gateway
DEMO_DUMP="$HOME/secure-gateway-demo.dump"
pg_restore --version
pg_restore --list "$DEMO_DUMP" | head -20
```

Восстановите архив в пустую БД при остановленном API:

```bash
pg_restore --host=127.0.0.1 --port=5432 --username=gateway_app \
  --dbname=secure_gateway --no-owner --no-acl \
  --single-transaction --password "$DEMO_DUMP"
```

Успешный `pg_restore` восстанавливает данные, структуру, последовательности, демонстрационные учётные записи и ревизию Alembic. Затем сверяйте результат:

```bash
.venv/bin/python -m alembic current
.venv/bin/python -m alembic heads
psql -h 127.0.0.1 -p 5432 -U gateway_app -d secure_gateway -W \
  -v ON_ERROR_STOP=1 <<'SQL'
SET TIME ZONE 'UTC';
SELECT COUNT(*) AS exchange_events,
       MIN(created_at) AS first_event_utc,
       MAX(created_at) AS last_event_utc
FROM public.exchange_events;
SELECT active_key_version FROM public.storage_settings;
SELECT key_version, COUNT(*) AS profiles
FROM public.signer_profiles
GROUP BY key_version
ORDER BY key_version;
SQL
```

Ревизия восстановленной БД должна совпасть с `alembic heads`. Если они расходятся, проверьте, что выбран нужный дамп и коммит исходников. Для проверки архива с исходным состоянием оставьте восстановленную версию схемы и существующие учётные записи. Сохраните число событий и границы периода, чтобы сверить журнал в клиенте.

Для **просмотра старого журнала** достаточно восстановленной БД и входа под аудитором. Для **просмотра зашифрованных профилей** перенесите в серверный `runtime/keys` файлы `storage-v*.key` тех версий, которые показал запрос. Для **повторного импорта с поиском по прежнему OID** нужен также исходный `oid-index-v1.key`. Активный ключ требуется для записи новых профилей. Используйте ключи именно этой демонстрационной базы и передавайте их отдельно от дампа. Каталог должен быть доступен пользователю, который запускает API.

```bash
install -d -m 700 runtime/keys
```

### Отдельный стенд с пустой базой

Этот вариант нужен только для независимого развёртывания с новым журналом. В пустой БД вместо `pg_restore` выполните:

```bash
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m server.seed
.venv/bin/python -m server.init_keys
.venv/bin/python -m server.register_storage_key
.venv/bin/python -m server.key_registry
.venv/bin/python -m server.create_user --username admin --full-name "Администратор стенда" --role security_admin
.venv/bin/python -m server.create_user --username operator --full-name "Оператор стенда" --role operator
.venv/bin/python -m server.create_user --username auditor --full-name "Аудитор стенда" --role auditor
```

Команды запросят пароли и их подтверждение. Генератор синтетических файлов импорта запускается из корня проекта командой `.venv/bin/python scripts/generate_demo_profiles.py`.

## 4. HTTPS на новой ВМ

Выберите вариант 4.1 для готовых серверных файлов или 4.2 для выпуска новых. После этого выполните общие шаги 4.3 и 4.4.

| Файл | Куда поместить |
|---|---|
| `server.crt` | На Debian. Nginx использует этот сертификат для HTTPS. |
| `server.key` | На Debian. Закрытый ключ должен соответствовать `server.crt`. Если переносится готовая серверная пара, передайте ключ отдельно от архива Windows-клиента. |
| `ca.crt` | На Debian для проверки цепочки. На Windows передаётся тот же публичный сертификат под именем `gateway-ca.crt`. |
| `ca.key` | Хранится у владельца демонстрационного УЦ. Нужен для выпуска сертификатов от этого УЦ. Для запуска Nginx с готовой парой достаточно `server.crt` и `server.key`. |

В готовом Windows-комплекте уже предусмотрен публичный `gateway-ca.crt`. Он подходит, если Nginx использует сертификат, подписанный соответствующим УЦ. Если имеется только Windows-комплект с публичным CRT, выпустите новую пару на Debian по варианту 4.2 и перенесите новый публичный CA на Windows по разделу 5.

### 4.1 Использовать существующий комплект

На чистой Debian-ВМ создайте рабочий каталог.

```bash
cd ~/secure-esia-gateway
install -d -m 700 runtime/tls
```

Из доверенного хранилища перенесите публичный сертификат УЦ, серверный сертификат и соответствующий закрытый ключ в этот каталог под именами `ca.crt`, `server.crt` и `server.key`. Если файлы находятся на Windows, можно передать их по SSH. Укажите локальный каталог, где подготовлены эти три файла.

```powershell
$DebianUser = 'имя_пользователя_Debian'
$SshPort = 2222
$ExistingTls = 'C:\путь\к\серверному_комплекту'
scp -P $SshPort "$ExistingTls\ca.crt" "$ExistingTls\server.crt" "$ExistingTls\server.key" "${DebianUser}@127.0.0.1:secure-esia-gateway/runtime/tls/"
if ($LASTEXITCODE -ne 0) { throw 'Не удалось передать серверный комплект на Debian.' }
```

### 4.2 Выпустить новый УЦ и серверный сертификат

В корне Debian-копии проекта выпустите сертификаты для адреса `https://127.0.0.1:8443`. Блок предназначен для нового каталога TLS. Если на ВМ уже есть сертификаты, используйте действующий комплект для выбранного адреса.

```bash
cd ~/secure-esia-gateway
(
  set -eu
  umask 077
  install -d -m 700 runtime/tls
  cd runtime/tls
  for existing_file in ca.key ca.crt ca.srl server.key server.csr server.ext server.crt; do
    if [ -e "$existing_file" ]; then
      echo "В runtime/tls уже есть $existing_file. Используйте вариант 4.1 или подготовьте пустой каталог."
      exit 1
    fi
  done

  openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 3650 \
    -subj '/CN=Secure ESIA Gateway Demo CA' \
    -addext 'basicConstraints=critical,CA:TRUE' \
    -addext 'keyUsage=critical,keyCertSign,cRLSign' \
    -keyout ca.key -out ca.crt

  openssl req -new -newkey rsa:3072 -sha256 -nodes \
    -subj '/CN=localhost' -keyout server.key -out server.csr

  cat > server.ext <<'TLS_EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:localhost,IP:127.0.0.1
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid,issuer
TLS_EXT

  openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key \
    -CAcreateserial -days 365 -sha256 -extfile server.ext -out server.crt

)
```

Для другого адреса API укажите его DNS-имя или IP в `subjectAltName` файла `server.ext` перед подписанием. После выпуска проверьте именно тот адрес, который будет введён в Windows-клиенте.

### 4.3 Проверить сертификат и настроить Nginx

Выполните для обоих вариантов. Блок сверяет серверный ключ с сертификатом и проверяет цепочку, назначение и IP-адрес сертификата.

```bash
cd ~/secure-esia-gateway
(
  set -eu
  chmod 700 runtime/tls
  chmod 600 runtime/tls/server.key
  certificate_public_key=$(openssl x509 -in runtime/tls/server.crt -pubkey -noout)
  server_public_key=$(openssl pkey -in runtime/tls/server.key -pubout)
  if [ "$certificate_public_key" != "$server_public_key" ]; then
    echo 'server.key не соответствует server.crt.'
    exit 1
  fi
  openssl verify -CAfile runtime/tls/ca.crt -purpose sslserver \
    -verify_ip 127.0.0.1 runtime/tls/server.crt
)
```

Ожидаемый результат — `runtime/tls/server.crt: OK`. При использовании имени DNS выполните проверку с `-verify_hostname имя` вместо `-verify_ip 127.0.0.1`. Продолжайте после успешной проверки.

На чистой ВМ установите сертификат и ключ Nginx. Следующий блок создаёт конфигурацию для этой ВМ.

```bash
sudo install -d -m 750 /etc/nginx/gateway-tls
sudo install -m 644 runtime/tls/server.crt /etc/nginx/gateway-tls/server.crt
sudo install -m 600 runtime/tls/server.key /etc/nginx/gateway-tls/server.key

sudo tee /etc/nginx/conf.d/secure-gateway.conf >/dev/null <<'NGINX'
server {
    listen 443 ssl;
    server_name localhost 127.0.0.1;

    ssl_certificate /etc/nginx/gateway-tls/server.crt;
    ssl_certificate_key /etc/nginx/gateway-tls/server.key;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX

sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
```

### 4.4 Запустить API как службу systemd и подготовить публичный сертификат

Выполните команды на Debian под пользователем, который клонировал проект и создал `.venv`. Служба будет работать от его имени, чтобы читать `.env` и ключи в `runtime/keys`. API по-прежнему слушает только `127.0.0.1:8000`, а HTTPS принимает Nginx. Если Uvicorn уже запущен вручную, остановите его через `Ctrl+C` в том терминале перед запуском службы.

```bash
(
  set -e
  cd ~/secure-esia-gateway
  project_dir=$(pwd -P)
  service_user=$(id -un)
  test -x "$project_dir/.venv/bin/python"
  test -r "$project_dir/.env"

  sudo tee /etc/systemd/system/secure-esia-gateway.service >/dev/null <<UNIT
[Unit]
Description=Secure ESIA Gateway API
Wants=postgresql.service
After=postgresql.service

[Service]
Type=exec
User=$service_user
WorkingDirectory=$project_dir
ExecStart="$project_dir/.venv/bin/python" -m uvicorn server.main:app --host 127.0.0.1 --port 8000
Restart=on-failure
RestartSec=3s

[Install]
WantedBy=multi-user.target
UNIT

  sudo systemd-analyze verify /etc/systemd/system/secure-esia-gateway.service
  sudo systemctl daemon-reload
  sudo systemctl enable --now secure-esia-gateway.service
  curl --fail --show-error --retry 5 --retry-connrefused --retry-delay 1 \
    http://127.0.0.1:8000/health
  curl --fail --show-error --cacert runtime/tls/ca.crt https://127.0.0.1:8443/health
  install -m 644 runtime/tls/ca.crt "$HOME/gateway-ca.crt"
  sha256sum "$HOME/gateway-ca.crt"
)
```

Оба запроса должны вернуть JSON со статусом `ok`. Служба продолжает работать после выхода из SSH и запускается при загрузке Debian. При аварийном завершении systemd попытается перезапустить API.

```bash
systemctl is-enabled secure-esia-gateway.service
systemctl is-active secure-esia-gateway.service
sudo journalctl -u secure-esia-gateway.service -n 50 --no-pager
```

После изменения `.env` или исходников перезапустите API командой `sudo systemctl restart secure-esia-gateway.service`. Если изменили файл службы, перед перезапуском выполните `sudo systemctl daemon-reload`. Вход пользователя и чтение журнала проверяются на Windows после восстановления.

## 5. Перенос CA на Windows и запуск клиента

Скопируйте с Debian только подготовленный публичный сертификат. Сверьте SHA-256 с результатом из раздела 4.4 и проверьте HTTPS через проброс VirtualBox.

```powershell
$DebianUser = 'имя_пользователя_Debian'
$SshPort = 2222
$PublicCa = Join-Path $env:USERPROFILE 'gateway-ca.crt'
scp -P $SshPort "${DebianUser}@127.0.0.1:gateway-ca.crt" $PublicCa
if ($LASTEXITCODE -ne 0) { throw 'Не удалось получить сертификат УЦ с Debian.' }
Get-FileHash -Algorithm SHA256 -LiteralPath $PublicCa
curl.exe --fail --show-error --ssl-revoke-best-effort --cacert $PublicCa https://127.0.0.1:8443/health
if ($LASTEXITCODE -ne 0) { throw 'Проверка HTTPS с выбранным сертификатом УЦ не прошла.' }
```

Ожидается HTTP 200 и JSON со статусом `ok`. Для локального демонстрационного УЦ параметр `--ssl-revoke-best-effort` позволяет Schannel продолжить проверку, когда источник данных об отзыве недоступен или отсутствует. Проверка цепочки по `$PublicCa` и IP-адреса сервера сохраняется.

Если установленный `curl.exe` не поддерживает этот параметр, проверку можно выполнить через уже установленный Python. Свой интерпретатор по умолчанию покажет `py --list`. Этот способ не требует Python 3.13 или окружения проекта.

```powershell
@'
import http.client
import json
import ssl
import sys

context = ssl.create_default_context(cafile=sys.argv[1])
connection = http.client.HTTPSConnection("127.0.0.1", 8443, context=context, timeout=10)
try:
    connection.request("GET", "/health")
    response = connection.getresponse()
    body = response.read().decode("utf-8")
    print(f"HTTP {response.status}")
    print(body)
    if response.status != 200 or json.loads(body).get("status") != "ok":
        raise SystemExit(1)
finally:
    connection.close()
'@ | py - "$PublicCa"
if ($LASTEXITCODE -ne 0) { throw 'Проверка HTTPS с выбранным сертификатом УЦ не прошла.' }
```

### 5.1 Запустить переданный Windows-комплект

Распакуйте весь комплект. В передаваемой сборке публичный CA находится в `runtime\certs\gateway-ca.crt` относительно папки `SecureEsiaGateway.exe`. Если новый стенд использует тот же УЦ, оставьте сертификат из комплекта. Если выбрали новый УЦ, замените этот CRT полученным файлом. Перед заменой закройте клиент. Укажите свой путь к папке сборки.

```powershell
$PackagePath = 'C:\путь\к\SecureEsiaGateway'
$PackageCa = Join-Path $PackagePath 'runtime\certs\gateway-ca.crt'
if (-not (Test-Path -LiteralPath $PublicCa -PathType Leaf)) { throw 'Сначала получите CA по разделу 5.' }
if ((-not (Test-Path -LiteralPath $PackageCa -PathType Leaf)) -or
    ((Get-FileHash -LiteralPath $PublicCa).Hash -ne (Get-FileHash -LiteralPath $PackageCa).Hash)) {
    New-Item -ItemType Directory -Force (Split-Path -Parent $PackageCa) | Out-Null
    Copy-Item -LiteralPath $PublicCa -Destination $PackageCa -Force
}
& (Join-Path $PackagePath 'SecureEsiaGateway.exe')
```

Если комплект собран по разделу 6, в переменной `$PackageCa` укажите `_internal\runtime\certs\gateway-ca.crt`. Для входа используйте `https://127.0.0.1:8443` и демонстрационные данные выбранной роли. Чтобы после запуска собрать собственный EXE, продолжите с подраздела 5.2.

### 5.2 Запустить Windows-клиент из исходников

Если репозиторий уже клонирован и переключён на указанный коммит, откройте PowerShell в корне проекта и перейдите к следующему блоку.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    git clone https://github.com/Pezu-git/secure-esia-gateway.git
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось клонировать репозиторий.' }
    Set-Location .\secure-esia-gateway
    git checkout --detach 5d4018fbb99319223c3e7db31483dc1c60c3ac11
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось переключиться на указанный коммит.' }
    git rev-parse HEAD
}
```

Выполните `py --list`, чтобы увидеть установленные интерпретаторы. В примере используется Python 3.11 x64. Если установлен Python 3.13 x64, задайте `$PythonVersion = '-3.13'`. Для смены версии интерпретатора используйте новое окружение.

```powershell
& {
    $ErrorActionPreference = 'Stop'
    $PythonVersion = '-3.11'
    $PublicCa = Join-Path $env:USERPROFILE 'gateway-ca.crt'
    if (-not (Test-Path -LiteralPath $PublicCa -PathType Leaf)) {
        throw 'Сначала получите сертификат УЦ по разделу 5.'
    }

    py $PythonVersion -c "import struct; assert struct.calcsize('P') == 8; print('Python x64')"
    if ($LASTEXITCODE -ne 0) { throw 'Проверьте выбранную версию и разрядность Python через py --list.' }
    py $PythonVersion -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось создать виртуальное окружение.' }
    $Python = '.\.venv\Scripts\python.exe'

    & $Python -m pip install -r .\requirements-client.txt
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить зависимости клиента.' }
    & $Python -m pip check
    if ($LASTEXITCODE -ne 0) { throw 'Обнаружены несовместимые зависимости.' }

    New-Item -ItemType Directory -Force .\runtime\certs | Out-Null
    Copy-Item -LiteralPath $PublicCa -Destination .\runtime\certs\gateway-ca.crt -Force
    & $Python -c "from PySide6.QtNetwork import QSslSocket; assert QSslSocket.supportsSsl(), 'PySide6 TLS unavailable'; print(QSslSocket.sslLibraryVersionString())"
    if ($LASTEXITCODE -ne 0) { throw 'Не удалось проверить поддержку TLS в PySide6.' }

    & $Python .\main.py
    if ($LASTEXITCODE -ne 0) { throw 'Клиент завершился с ошибкой.' }
}
```

В окне входа укажите `https://127.0.0.1:8443` и используйте демонстрационную учётную запись из введения отчёта. Сначала войдите под аудитором и откройте журнал обмена. При фильтрации используйте время UTC и верхнюю границу позже последнего события из запроса в разделе 3. Проверьте наличие прежних записей и сохранение XLSX. Затем закройте клиент перед сборкой.

## 6. Сборка нового SecureEsiaGateway.exe

Из корня Windows-копии проекта в той же PowerShell-сессии выполните:

```powershell
$Python = '.\.venv\Scripts\python.exe'
& $Python -m pip install 'PyInstaller==6.22.3'
if ($LASTEXITCODE -ne 0) { throw 'Не удалось установить PyInstaller.' }
& $Python -m PyInstaller --version

if (Test-Path .\dist\SecureEsiaGateway) {
    throw 'Переместите предыдущую папку dist\SecureEsiaGateway перед новой сборкой.'
}
& $Python -m PyInstaller --noconfirm --onedir --windowed --name SecureEsiaGateway `
    --add-data "runtime/certs/gateway-ca.crt:runtime/certs" .\main.py
if ($LASTEXITCODE -ne 0) { throw 'Сборка PyInstaller завершилась с ошибкой.' }

$Package = '.\dist\SecureEsiaGateway'
$Exe = Join-Path $Package 'SecureEsiaGateway.exe'
$Ca = Join-Path $Package '_internal\runtime\certs\gateway-ca.crt'
if (-not (Test-Path -LiteralPath $Exe -PathType Leaf)) { throw 'EXE отсутствует.' }
if (-not (Test-Path -LiteralPath $Ca -PathType Leaf)) { throw 'Сертификат в сборке отсутствует.' }
if ((Get-FileHash -LiteralPath $Ca).Hash -ne (Get-FileHash .\runtime\certs\gateway-ca.crt).Hash) {
    throw 'Сертификат в сборке не совпадает с сертификатом стенда.'
}
Get-Item -LiteralPath $Exe, $Ca | Select-Object FullName, Length
```

У новой сборки по этой команде следующая структура:

```text
SecureEsiaGateway/
├── SecureEsiaGateway.exe
└── _internal/
    ├── зависимости PyInstaller
    └── runtime/
        └── certs/
            └── gateway-ca.crt
```

В этом коммите клиент определяет путь к сертификату относительно каталога Python-модуля. В стандартной сборке PyInstaller `onedir` этот путь начинается с `_internal`. Параметр `--add-data` помещает сертификат в нужный подкаталог.

Для передаваемой готовой сборки применяйте подраздел 5.1. В случае ошибки «Не удалось прочитать сертификат центра» проверьте путь, указанный в окне, и наличие публичного сертификата своего стенда по этому пути.

## 7. Проверка готового комплекта и упаковка

Скопируйте **всю** папку `dist\SecureEsiaGateway` за пределы рабочей копии и запустите EXE из этой копии. Используйте HTTPS-адрес стенда и ту же демонстрационную учётную запись.

```powershell
$CheckRoot = Join-Path $env:USERPROFILE ('SecureEsiaGateway-check-{0}' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
New-Item -ItemType Directory -Path $CheckRoot | Out-Null
Copy-Item -LiteralPath .\dist\SecureEsiaGateway -Destination $CheckRoot -Recurse -Force
$CheckedPackage = Join-Path $CheckRoot 'SecureEsiaGateway'
& (Join-Path $CheckedPackage 'SecureEsiaGateway.exe')
```

Проверка считается пройденной, когда выполнены следующие действия:

1. Восстановленная ревизия Alembic соответствует исходникам, число событий совпадает с исходным стендом.
2. С Windows доступен `/health` по HTTPS, а окно входа открывается у версии из исходников и у скопированного `.exe`.
3. Через `.exe` выполнен вход под аудитором, отображаются прежние события и открывается сформированный XLSX.
4. При дополнительной проверке с исходными ключами оператор открывает один ранее сохранённый профиль. Дальнейшие изменения профилей и журнала выполняйте после базовой сверки, чтобы её результат относился к состоянию дампа.

Закройте клиент и запакуйте проверенный комплект целиком. Например, для новой сборки:

```powershell
$WindowsZip = Join-Path $PWD ('SecureEsiaGateway-Windows-x64-{0}.zip' -f (Get-Date -Format 'yyyyMMdd-HHmmss'))
Compress-Archive -LiteralPath $CheckedPackage -DestinationPath $WindowsZip
Get-FileHash -Algorithm SHA256 -LiteralPath $WindowsZip
```

В архив сдачи включаются исходники, инструкция, `secure-gateway-demo.dump` и ZIP Windows-клиента. Отчёт DOCX загружается отдельно. В комплекте клиента находится публичный сертификат CA, а серверные секреты и закрытые ключи хранятся отдельно.

## 8. Если проверка остановилась

| Симптом | Что проверить |
|---|---|
| SSH или HTTPS не открывается с Windows | Проверьте NAT, фактическое значение `$SshPort` и проброс HTTPS. `Test-NetConnection 127.0.0.1 -Port 8443` проверит доступность порта HTTPS. |
| API не запускается или прямой `/health` недоступен | Проверьте `sudo systemctl status secure-esia-gateway.service --no-pager` и `sudo journalctl -u secure-esia-gateway.service -n 50 --no-pager`. Если порт `8000` занят тестовым Uvicorn, остановите его в исходном терминале и перезапустите службу. |
| Прямой `/health` на Debian работает, через HTTPS возвращается 502 | Проверьте адрес Uvicorn в `proxy_pass` и состояние API. `sudo journalctl -u nginx -n 50 --no-pager` покажет сообщения службы Nginx. |
| HTTPS сообщает о недоверенном сертификате или несовпадении имени | Проверьте выдавший CA, соответствующую запись SAN и путь к публичному сертификату. При смене CA замените CRT в комплекте и перезапустите клиент. |
| Журнал пуст, хотя SQL показывает события | Проверьте, что API запущен с этой `DB_NAME`, и выберите правильный журнал и период UTC. |
| Журнал виден, а старый профиль не читается | Сверьте версию ключа профиля и файл в серверном `runtime/keys` по разделу 3. |
| В исходниках вход работает, в `.exe` сертификат не найден | Проверьте путь, который сообщает конкретная сборка, и наличие CRT после копирования всей папки. |

## 9. Создание дампа на исходном стенде

Этот раздел относится к машине, на которой уже есть демонстрационная база. Проверьте подключение и запишите число событий и период в UTC по запросу к `public.exchange_events` из раздела 3. Используйте `pg_dump` основной версии исходного сервера. Пароль `gateway_app` вводится по запросу.

```bash
(
  set -eu
  umask 077
  submission_dir="$HOME/secure-gateway-submission"
  mkdir -p "$submission_dir"
  dump_file="$submission_dir/secure-gateway-demo.dump"
  temporary_dump=$(mktemp "$submission_dir/.secure-gateway-demo.XXXXXX")
  trap 'rm -f -- "$temporary_dump"' EXIT

  pg_dump --host=127.0.0.1 --port=5432 --username=gateway_app \
    --dbname=secure_gateway --format=custom --password \
    --file="$temporary_dump"
  archive_contents=$(pg_restore --list "$temporary_dump")
  for table in users signer_profiles exchange_events; do
    grep -F "TABLE DATA public $table " <<<"$archive_contents"
  done

  mv -- "$temporary_dump" "$dump_file"
  sha256sum "$dump_file"
  ls -lh "$dump_file"
)
```

Справочные материалы включают [параметры curl](https://curl.se/docs/manpage.html#--ssl-revoke-best-effort), [настройку HTTPS в Nginx](https://nginx.org/en/docs/http/configuring_https_servers.html), [PostgreSQL pg_dump](https://www.postgresql.org/docs/current/app-pgdump.html), [PostgreSQL pg_restore](https://www.postgresql.org/docs/current/app-pgrestore.html), [PyInstaller — параметры сборки](https://pyinstaller.org/en/stable/usage.html), [PyInstaller — пути во время выполнения](https://pyinstaller.org/en/stable/runtime-information.html).
