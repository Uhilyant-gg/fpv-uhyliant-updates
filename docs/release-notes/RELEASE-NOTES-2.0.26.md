# FPV Uhyliant 2.0.26

Test-channel build: updates finish even when the program is slow to close.

- After "Так, перезапустити" the program asks itself to close and, if something hangs while
  closing, ends its own process after 8 s.
- The update helper waits 30 s for the program; if it is still running it ends it and goes on
  with the update instead of stopping with an error.
- A failed update no longer shows an English error window with a traceback: the reason goes to
  updater.log and the program that was there starts again.
- Stations on 2.0.25 or older still use their own update helper; if their update stops with
  "application did not exit before update timeout", install 2.0.26 once with the Setup file.
- The device archive is a compact button right of "+ Додати камеру" on the home screen, with the
  number of archived cameras; it left the main menu.
- Camera cards always show every kind of connection; only the ones that answer are lit, the chosen
  one is framed (no more "+" for the rest).
- Each camera gets an ID when it is added (six characters, the same on every station of a group,
  never changed, shown in the camera's settings). The name is optional; a camera without a name
  shows its ID on the home screen. Names the station used to make up ("OpenIPC 192.168.1.10") are
  turned into no name, and finding a camera again never replaces the pilot's name.
- "Сервери" on the top panel: a drop-down list of the servers this station works with (one per
  account, the local one included) with the owner and the number of cameras, a settings button on
  each (the current one opens its settings, another one asks to move to it first: moving restarts
  the station with that server's cameras) and "Додати сервер" under the list. The owner's call sign
  now comes with the join answer of the group server.
- The servers list shows whether each server is there: a joined server is asked over the group's
  ZeroTier network (green answers, red does not), the own server is green when the station works
  on it and amber ("зупинено") while the station is on another account. The own server's invitation
  code is in its row with a copy button.
- No switching servers in flight (the button is grey, and the station refuses it too).
- Account settings: "Вийти з сервера" (member: leaves the group network, cameras stay on the
  server), "Видалити сервер групи" (owner) or "Видалити локальний акаунт", asked first; the station
  restarts on another account or in the wizard. The left account's data folder is put aside, not
  deleted; the first account's folder is never reused for a new account.
- Servers joined earlier learn their owner's call sign on the next sync.
- Accounts are pilots: call sign, e-mail, one password and personal settings; each account has its
  own list of servers. "👤" on the top panel lists the accounts of the station (moving to another
  one asks for its password, ⚙ on each, "Додати акаунт" under the list). A new account has no
  server; servers are added in "Сервери". Servers have no password of their own: the group servers
  know the pilot by a key derived from the account's password. "Вийти з усіх серверів" keeps the
  account. The accounts of 2.0.24-2.0.26 are moved by themselves (same call sign and e-mail = one
  account with several servers; personal settings copied from the server used last). "Акаунт" left
  the menu; the station's name and the backup are in "Налаштування станції → Станція".
