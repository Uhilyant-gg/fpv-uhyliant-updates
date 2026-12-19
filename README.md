# FPV Uhyliant

Наземна станція для FPV-польотів з камерами OpenIPC під Windows: пошук камер у мережі, відео, OSD з телеметрією (MAVLink / MSP / CRSF), попередження в польоті, пульт через USB, пресети налаштувань під кожен дрон, запис відео польоту (за замовчуванням MKV, MP4 — на вибір; кнопка «● REC» або F9), зашифровані резервні копії та безпечне оновлення прошивки камер (прошивка Uhiles) і самої програми. Є робота через мережу: групи станцій на WireGuard, Starlink, віддалений політ — див. `docs/REMOTE_OPERATIONS_CONCEPT.md`.

Програма написана на Python + PySide6 (Qt Quick / QML).

## З чого почати

| Що потрібно | Де |
|---|---|
| Запустити з вихідного коду (Windows) | `BOOTSTRAP.bat` у корені, далі `src/RUN.bat` |
| Як влаштована програма і правила безпеки | [`DEVELOPMENT_GUIDE.md`](DEVELOPMENT_GUIDE.md) |
| Що зроблено і що далі | [`DELIVERY_ROADMAP.md`](DELIVERY_ROADMAP.md) |
| Як має поводитися інтерфейс | [`PRODUCT_UX.md`](PRODUCT_UX.md) |
| Правила для роботи з ШІ-помічником, поточний стан | [`CLAUDE.md`](CLAUDE.md) |
| Мережа, групи, віддалена робота (рішення) | [`docs/REMOTE_OPERATIONS_CONCEPT.md`](docs/REMOTE_OPERATIONS_CONCEPT.md) |
| Діагностика мережі, публікація оновлень | [`docs/`](docs/) |
| Історія випусків, нотатки, архів | [`docs/notes/`](docs/notes/), [`docs/archive/`](docs/archive/) |

## Перевірки

```bash
pip install -r src/requirements-dev.txt
python tools/project_doctor.py
```

Project Doctor запускає компіляцію, усі тести застосунку й інструментів і перевіряє узгодженість документів стану. Повний набір, а також lint (`ruff`), запуск інтерфейсу, перевірку Windows-пакета та тести з віртуальною камерою виконує CI (`verify.yml`) на кожен pull request; локально достатньо `ruff format src tools && ruff check src tools` і тестів змінених файлів (`cd src/app && python -m pytest -q -p no:cacheprovider <файли>`). CI використовує Python 3.11.

Програмні тести й симулятор не замінюють перевірку на реальному обладнанні.

## Репозиторій оновлень

Цей репозиторій також є статичним сховищем оновлень для станції.

### Структура

- `test/release.json` - signed test channel manifest after publishing (a station follows the stable channel; test builds only with «Отримувати тестові версії» ticked).
- `test/packages/` - update ZIP packages.
- `stable/` - stable channel: a tested build is promoted to it by the workflow `release-channel.yml`
  (`tools/release_channels.py`; the same workflow withdraws a bad version). The signed manifests live in the public
  releases repository.
- `development/` - development channel placeholder.
- `tools/` - release build, signing, local serving and verification utilities.

### Публікація

The repository can be published as a static site. Set the station Manifest URL to:

`<BASE_URL>/test/release.json`

The package URL embedded in the signed manifest must use the same real public base URL.

### Підпис

Do not commit a private Ed25519 release key. The client contains only its pinned public key. `release.json` is signed before publication.

### Локальна перевірка

1. Produce/sign `test/release.json` using a private key matching `test/release-public-key.pem`.
2. Run `python -m http.server 8080` in the repository folder.
3. Use `http://127.0.0.1:8080/test/release.json` as the station manifest URL.

The checked-in `release.unsigned.json` intentionally contains `__BASE_URL__` and is not a publishable signed manifest.
