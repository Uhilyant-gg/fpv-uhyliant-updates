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

- Now (2026-12-01): 2.0.31 is out (test). Fix list for the next build (agreed, not started):
  1. Icons: the desktop shortcut keeps the old icon (glasses); the taskbar shows the default window
     icon instead of the new quad. Fix both — the shortcut remade with a fresh-named icon file so
     Windows does not reuse the cached old one; an explicit AppUserModelID + window icon for the taskbar;
     a package check that the icon is embedded.
  2. Rename «Журнал та записи польотів» to «Польотні логи» (detail «Що сталося в кожному польоті, і
     відео»). Add a «Що записується ▸» list of everything the flight log keeps. Add to the log: roll
     and pitch, ping to the group server, fps and bitrate of each extra stream, «Авто» switches (to what
     and why), map marks the pilot placed. Do NOT log the drone's GPS position (owner decision).
- Paid distribution / anti-copying (owner decided direction А, 2026-12-01): make THIS repo private and
  serve updates from a new PUBLIC repo «Uhilyant-gg/fpv-uhyliant-releases» that holds only signed,
  finished update files (manifest + packages), no source. The build stays here (private), and at the
  end publishes the signed manifest + built package to the public releases repo. Zero-downtime order:
  (1) DONE: owner created the public repo and the secret RELEASES_REPO_TOKEN;
  (2) DONE in code (PR after 2.0.31): the signed manifest's package URL points at the public repo's
  Releases; the pipeline uploads the package there and pushes <channel>/release.json to it, and still
  commits the manifest here (old Pages keeps working); the updater reads the public URL first
  (SOURCES; on a version tie the first source wins). Owner still must enable Pages on the public repo
  (Settings → Pages → Deploy from a branch: main / root) before the next release; (3) cut one release to fill the new repo; (4) owner makes
  this repo private ONLY after every station runs a version that reads the public URL (≥ the next
  release); a station still on 2.0.31 reads only the old URLs and would stop getting updates; (5) later drop the old URL. The station today reads the manifest from
  uhilyant-gg.github.io/fpv-uhyliant-updates/<channel>/release.json (+ raw mirror) and the package from
  this repo's Releases — both go dark when private, so both must move to the public repo. Branch
  protection on main is still owner-only to enable (Settings → Rules → Ruleset «ЗАХИСТ»). Later, separate:
  per-station licence key tied to the PC and checked via the planned cloud account; harden the built app.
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
