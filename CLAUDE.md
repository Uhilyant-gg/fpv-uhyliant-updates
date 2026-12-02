# FPV Uhyliant: notes for AI-assisted development

- Read `DEVELOPMENT_GUIDE.md`, `PRODUCT_UX.md`, `DELIVERY_ROADMAP.md` and `docs/REMOTE_OPERATIONS_CONCEPT.md` before changing code.
- **Maximum automation is an owner directive for the whole project.** Before adding any field, button or step, apply the
  maximum-automation checklist in `DEVELOPMENT_GUIDE.md`: the station detects, configures and verifies by itself, and asks
  the operator only for what it cannot know.
- The product owner is not a programmer: explain results in simple Ukrainian, show screenshots of UI changes.
- Work on branch `automation/copilot-autopilot`, open PRs to `main`; merge your own PR only when CI is fully green.
- Checks before a PR: `ruff format src tools && ruff check src tools`, `cd src/app && python -m pytest -q -p no:cacheprovider .`,
  `python tools/project_doctor.py` (READY), and the QML smoke tests under xvfb.

## Working economically (owner decision, 2026-11-29)

- Short answers in simple Ukrainian: what was done and what is needed from the owner; no long explanations.
- One screenshot per UI change, not several.
- Run the full checks once, before committing, not after every small step.
- Do not re-ask what is already decided: decisions live in `docs/REMOTE_OPERATIONS_CONCEPT.md`.
- When offering options, mark the recommended one; "роби як радиш" means take it.
- Owner rule (2026-12-01): when anything is unclear, ask first and propose options (how to do it better,
  the recommended one marked); do the work only after the owner agrees.
- A new big topic starts in a new session; keep the open items below current so the next session can start from them.

## Open items (keep current)

- Now (2026-12-02): 2.0.32 RELEASED to the test channel (run 46788040470 green; public manifest
  uhilyant-gg.github.io/fpv-uhyliant-releases/test/release.json = 2.0.32; installer in the public repo releases).
  The owner installs 2.0.32 by hand once and tests it; collect remarks into a fix list, release only on «запуск».
  Fixes for 2.0.33 (done on the branch, not released): taskbar icon (windows get the .ico via WM_SETICON;
  desktop / Start menu / pinned shortcuts get AppUserModelID + fresh icon, shortcut VERSION 4); every video
  stream, thermal included, shows the camera icon (sidebar and extra windows); window buttons hide the
  moment the mouse leaves, a map over another window shows its buttons/strip/corner only under the mouse;
  fit/fill = one button by the window's number (under the mouse); the stream's ⚙ is now «Картинка»:
  brightness, contrast, saturation, shadows (gamma), sharpness, anti-fog (GPU shader
  src/app/shaders/picture.frag.qsb, PictureEffect.qml; in recording/broadcast «з OSD»/«усе як на
  екрані», not in «чисте відео»); 180°/mirror and the quality block removed; no stabilisation (owner:
  adds latency); the picture dialog is short and half see-through. Sound: tile only when the camera has
  sound, always in the flight-screen setup (there it only looks real: setupSim.audio); minimal half
  see-through panel (🔊 loudness, 🎤 mic + sensitivity, Мова/Чіткіше/Найкраще). ⧉ on every window
  (video and map), also with one display: a separate Windows window, ✕ or ⧈ returns it. Every popup and
  menu over the flight screen uses theme.glass (surface at 72 %). «◉ LIVE» always beside REC: without an
  address it is grey, its hint says how, a click opens «Налаштування станції» → «Трансляція». 2.0.32 contents:
  OSD tiles drag again in the app (made once, by count — the list is rebuilt on every telemetry sample);
  the map window moves by its strip and resizes (preventStealing: the map's own drag took the mouse);
  new windows stack top-right one under another; 4th ready layout «Усе стовпчиком праворуч»; one ✓ in
  the stream presets menu; stream icons: every video = camera (no USB plug; thermal too since 2026-12-02);
  OSD settings as six numbered cards, preset rename/copy/delete under «⋯»; «Польотні логи» with
  «Що записується ▸», the log adds roll/pitch, server ping, fps of extra streams, «Авто» switches with
  the reason, map marks (no GPS position); icons: AppUserModelID + window icon, the desktop shortcut
  remade (VERSION 3) with a fresh-named .ico copy, a package check for the icon; LICENSE (proprietary).
  First release from the public releases repo.
- Paid distribution / anti-copying (2026-12-01): the owner decided to KEEP this repo public for now
  (a private repo would cost Actions minutes — Windows counts double over the free 2000 min — and CodeQL
  / secret scanning). Done anyway (PR #240): updates are served from the public repo
  «Uhilyant-gg/fpv-uhyliant-releases» (secret RELEASES_REPO_TOKEN, Pages on main / root): the signed
  manifest points its download there, the pipeline uploads the package there and pushes
  <channel>/release.json to it, the station reads it first. Since 2.0.32 (main is protected by the
  ruleset «ЗАХИСТ», GitHub Actions is not a bypass actor — owner's choice) the release does NOT commit the
  manifest here any more, only pushes the tag; the old address here stays at 2.0.31, so a station on
  2.0.31 installs 2.0.32 by hand once (the owner did / does), then updates come from the public repo.
  So the repo can go private later without breaking updates (a station must first run a version
  ≥ the next release, or install that one by hand). Agreed to add: a LICENSE «власницьке ПЗ, усі права
  захищено» (legal protection only; a public repo cannot be protected technically). Later, if the
  product goes paid: make this repo private, a per-station licence key tied to the PC (cloud account),
  harden the built app. Branch protection on main is still owner-only (Settings → Rules → «ЗАХИСТ»).
- Paused (owner, 2026-12-02): a new looping «по колу» teaching video for the flight-screen setup with data
  simulated to match it. A video generated over aerial photos was tried and rejected («не підходить»); do not
  restart it until the owner brings it up again.
- Proposed, not agreed: group server status card with self-check, group action log, group server
  backup to a file.
- Cloud accounts (decided, not started): Cloudflare Worker for accounts, sign-in on another PC pulls the
  account's servers and settings, password recovery by e-mail through Brevo (verified sender, no domain
  for now). The owner creates the Cloudflare and Brevo accounts; keys only through the secure form.
- "+ Додати камеру" with automatic flashing and built-in checks; camera ⚙ (FC port/baud, plugins later).
- Starlink на польотному екрані: стан і затримка в польотній панелі, дві OSD-плитки (стан, якість),
  червоний банер «ЗЛІТ ЗАБОРОНЕНО» під час оновлення/перезавантаження антени (відсотки — від антени).
  Це локальна готовність станції; фізичний ARM з пульта не блокується. Окремий майбутній епік:
  пульт у режимі джойстика → канали → камера (потребує заліза й safety-контракту). Аудит UART: «Обладнання» → «Перевірити UART» (read-only: що на кожному порту камери, чи видно RC-вхід CRSF).
- Трансляція відео: окрема вкладка «Трансляція» в налаштуваннях станції; вибір — чисте відео / відео з OSD /
  усе як на екрані, розмір, кадри, бітрейт; будь-яка адреса (rtsp/rtsps/rtmp/rtmps/srt, логін в адресі)
  у сховищі Windows; без другого підключення до камери; повтор кожні 5 с; втрата сигналу з дрона
  не обриває ефір (заставка «Немає сигналу з дрона»); бітрейт сам знижується/повертається;
  Windows не засинає під час ефіру. Резервний сервер не потрібен (рішення власника). Лишилося: перевірити
  на реальному сервері, YouTube/Facebook і SRT.
- Імовірна зона приземлення: read-only OSD-картка (кнопка в лівій панелі, off за замовчуванням,
  стан зберігається). Оцінка області за виміряним вектором швидкості, вертикальною швидкістю, висотою
  над точкою зльоту й вітром (поки прогноз). На відео — кружечок, що зсувається за напрямком зносу (припущення: камера дивиться вперед, FOV 120°; карта виключена). Лишилося: реальний terrain/AGL, виміряний вітер, модель опору.
- Not yet verified on real hardware: «Перенесення даних» (save to a flash drive, restore on another PC, restart),
  the station installing and setting up ZeroTier by itself (one UAC "Так"), ZeroTier controller on Windows, firewall, camera join, composed
  recording performance, the account key in Windows Credential Manager, the video broadcast to a real
  media server, YouTube/Facebook and SRT, and the probable landing area against real flight data.
