# Набір доказів дня тестів

План дня: `docs/TEST_DAY_PLAN_UA.md` (сторінка для власника: https://claude.ai/artifact/4VnsSWA1XQVssdKKXTFkfu).
Набір лише **читає** — ні на ПК, ні на камері нічого не змінює, у станції теж (її `camera_known_hosts` лише читається).

```powershell
python tools\test_day\collect.py --label start
python tools\test_day\collect.py --label bench-lan --host 192.168.1.10 --seconds 120
python tools\test_day\collect.py --label after-flash --host 192.168.1.10 --no-pc
```

Папка: `%LOCALAPPDATA%\FPV-Uhyliant\test-day\<дата>\<час>-<крок>\` (або `--out`), у ній `summary.md`:

- `pc/` — Windows (сон, план живлення, очікуване перезавантаження, WSL), мережа (ipconfig, маршрути, arp, брандмауер,
  ping інтернету, Starlink і камери), ZeroTier (як його бачить станція), IPv6, обладнання (CP2102, CH341A, польотники,
  пульти), декодування відео (PyAV/FFmpeg/GStreamer), навантаження: процесор ПК і станції, відеодекодер відеокарти;
- `station/` — журнали станції, найновіші 20 звітів про збої і 20 звітів;
- `camera/` — по SSH: чип, сенсор, прошивка, флеш (/proc/mtd), U-Boot, MAC, majestic.yaml (і чи є його копія на
  флеші), «Адреса станції», файли станції на камері (ID, мітка, агент, сторож, «забування»), процеси, AF_PACKET/raw у
  ядрі, ZeroTier, /metrics; процесор (усього й кожного процесу: majestic, uhagent…) і температура за `--seconds`;
  з ПК: TCP-час до 22/80/554/5770, RTSP DESCRIBE.

Вхід на камеру — як у станції: свій пароль камери з «Диспетчера облікових даних» (`camera/<id>`; лише якщо ключ камери
вже відомий станції), потім заводський. У файлах лише «own»/«factory», пароль — ніколи: всі використані паролі
замінюються, значення ключів password/secret/token маскуються, база станції, токени й ключі не копіюються, а в кінці
кожен файл перевіряється ще раз (знайдений секрет = файл видалено, код виходу 2). Код 3 — не вдалося увійти на камеру.

`clock.html` — годинник для затримки «скло-до-скла»: камера знімає його, поруч відео станції, один знімок екрана.

Перевірено на віртуальній камері (CI: крок «Test-day kit against the virtual camera»).

## Відео в русі (`motion.py`) — ЗМІНЮЄ налаштування камери

На відміну від `collect.py`, `motion.py` по черзі змінює налаштування камери (витримка, антимерехтіння, шумодав,
intra-refresh, кадр-інтервал, 60 к/с), на кожному кроці пише відео `<крок>.h265`, розміри кадрів і справжню
витримку/підсилення з `/metrics`, а в кінці **завжди** повертає власні налаштування камери (вони спершу збережені в
`original.json`; вручну — `--restore <папка>`). Якщо majestic не прийняв ключ (його немає в цій прошивці), крок
одразу повертається. Порядок кроків і що дивитися — у плані дня тестів, розділ «Відео в русі».

```powershell
python tools\test_day\motion.py --host 192.168.1.10 --steps base,noflicker,exp8,exp4,exp2
python tools\test_day\motion.py --host 192.168.1.10 --restore .\motion-20261210-101500
```

## Наша прошивка проти офіційної (`tools/firmware_compare/compare.py`)

Однакові заміри на камері з офіційною і з нашою прошивкою (план, блок «Наша прошивка проти офіційної»). На час замірів
камера шле відео на цей ПК, потім її налаштування повертаються. Вхід на нашу прошивку — ключем станції з Windows
(Credential Manager, лише в пам’яті), на офіційну — як у `collect.py`.

```
python tools\firmware_compare\compare.py measure --host 192.168.1.10 --kind official --label офіційна --out official.json
python tools\firmware_compare\compare.py measure --host 192.168.1.10 --kind uhyliant --label наша --reboot --out ours.json
python tools\firmware_compare\compare.py report official.json ours.json --out порівняння.html
```
