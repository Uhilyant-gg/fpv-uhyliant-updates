# Довідник uh-meet

`worker.js` — маленька програма на Cloudflare, де ПК групи й камери записують, де вони зараз.
Записи лежать у Durable Object: новий запис видно одразу (у Workers KV до того — лише через ~60 с).

Видати (з цієї папки, у PowerShell, на ПК з Node.js):

```powershell
cd tools\meet_worker; npx wrangler deploy
```

Перший раз відкриється браузер зі сторінкою входу Cloudflare, а потім із запитом «Allow Wrangler to make
changes to your Cloudflare account?» — натиснути «Allow». Адреса довідника лишається та сама.
