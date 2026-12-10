# Довідник uh-meet

`worker.js` — маленька програма на Cloudflare, де ПК групи й камери записують, де вони зараз.
Записи лежать у Durable Object: новий запис видно одразу (у Workers KV до того — лише через ~60 с).

Видати (з цієї папки, у PowerShell, на ПК з Node.js):

```powershell
cd tools\meet_worker; npx wrangler deploy
```

Перший раз відкриється браузер зі сторінкою входу Cloudflare, а потім із запитом «Allow Wrangler to make
changes to your Cloudflare account?» — натиснути «Allow». Адреса довідника лишається та сама.

## Перевірка ззовні, чи відкритий порт ПК групи (TURN, один раз)

Станція сама перевіряє ззовні, чи дрони дістануться до ПК групи: сервер TURN від Cloudflare шле на білу адресу
ПК один пакет WireGuard і дивиться, чи прийшла відповідь. Для цього довіднику потрібен ключ TURN (безкоштовно до
1000 ГБ на місяць; перевірка займає кілька кілобайт):

1. Cloudflare → «Realtime» → «TURN Server» → «Create» (назва будь-яка, напр. `uh-probe`).
2. Скопіювати «Turn Token ID» і «API Token» і вписати їх у довідник (кожну команду окремо, значення вставити, коли
   спитає):

```powershell
cd tools\meet_worker; npx wrangler secret put TURN_KEY_ID
```

```powershell
cd tools\meet_worker; npx wrangler secret put TURN_KEY_API_TOKEN
```

3. `npx wrangler deploy` (як вище). Без ключа станція пише «ззовні не перевірено» й працює як раніше.
