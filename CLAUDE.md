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

- Done after 2.0.29 (not released yet, owner batches): station settings without the «Мережа ZeroTier» tab
  (ZeroTier state in «Сервери», on the card of a device on ZeroTier, PC node ID in the device ⚙; controller
  subtitle «Не підключено»); updates are found without a restart (every 10 min, retry after a failed check,
  past GitHub caches); the map stops where it is let go (own Map without Qt's flick/tilt); a typed MGRS point
  opens on the map at zoom 15 and the area around it loads first; a small map window shows its buttons always.
- Now (2026-12-01): 2.0.29 is out in the test channel (after 2.0.28). 2.0.29: ZeroTier downloads
  again (its server answered 403 to Python's default User-Agent; now «FPV-Uhyliant/<version>»), ready
  window layouts + «Вільне розміщення», the setup banner hides down, OSD text-only with a fine grid,
  OSD tiles (eye / hand), no OSD settings preview, OSD preset per device, speed in km/h (decisions in
  docs/REMOTE_OPERATIONS_CONCEPT.md, «OSD»). The owner tests 2.0.29 (first: ZeroTier self-install
  with one UAC «Так»): wait for remarks and fix them. The owner batches fixes and says when to
  release. `wip/plain-copies` is superseded and can be deleted.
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
