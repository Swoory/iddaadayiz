# iddaadayiz — Ücretsiz Anlık Telegram Komut Webhook'u (Cloudflare Workers)

Normalde `/kasa`, `/kupon`, `/gununmaclari` ve `/karne` komutları hiçbir ek hesap gerekmeden günde 5 kez (`08:30 / 13:45 / 18:15 / 21:30 / 01:15 TR`) GitHub Actions üzerinden zaten yanıtlanır.

Komutlara **7/24 1 saniyenin altında anında yanıt** almak istersen ücretsiz Cloudflare Workers katmanına (0 TL, kredi kartsız) şu 3 adımda bağlayabilirsin:

1. [dash.cloudflare.com](https://dash.cloudflare.com) → **Workers & Pages** → **Create Worker** → `iddaadayiz-tg` adıyla oluşturup `telegram_webhook.js` dosyasının içeriğini yapıştır ve **Deploy** et.
2. Worker sayfasında **Settings → Variables and Secrets** altına şu 3 **Secret** değerini ekle:
   - `TELEGRAM_BOT_TOKEN` — BotFather token'ın
   - `TELEGRAM_CHAT_ID` — Kendi Telegram sayısal ID'n
   - `WEBHOOK_SECRET` — Kendin belirleyeceğin rastgele bir şifre (örn. `iddaa_gizli_2026`)
3. Tarayıcıdan tek seferlik şu adresi aç:
   `https://iddaadayiz-tg.<hesabin>.workers.dev/setup-webhook?secret=iddaa_gizli_2026`
   Ekranda `{"ok":true,"result":true,"description":"Webhook was set"}` gördüğünde anlık komutlar aktif olur. (GitHub Actions tarafı webhook aktifken `getUpdates` çakışmasını otomatik algılayıp sessizce atlar.)
