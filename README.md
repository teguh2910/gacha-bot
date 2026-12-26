# Discord Music Bot (Python)

Bot Discord untuk memutar musik di voice channel menggunakan `discord.py`, `yt-dlp`, dan `FFmpeg`.

## Fitur

- `/play <query>` — Putar lagu atau playlist (URL YouTube playlist / video / pencarian judul, maks. 50 lagu per playlist)
- `/pause` — Jeda lagu
- `/resume` — Lanjutkan lagu
- `/skip` — Lewati lagu saat ini
- `/stop` — Hentikan musik dan kosongkan antrian
- `/queue` — Lihat daftar antrian lagu
- `/nowplaying` — Lihat detail lagu yang sedang diputar
- `/volume <1-100>` — Atur volume audio
- `/loop <mode>` — Ulangi lagu (`off`, `track`, `queue`)
- `/shuffle` — Acak antrian
- `/leave` — Keluar dari voice channel
- Auto-disconnect setelah 5 menit idle atau jika voice channel kosong

## Prasyarat

- Python 3.10+ (disarankan)
- `ffmpeg` terinstal di sistem

## Instalasi

1. Buat virtual environment & install dependensi:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

2. Salin `.env.example` menjadi `.env`:

```bash
cp .env.example .env
```

3. Isi `DISCORD_TOKEN` di file `.env` dengan token bot dari [Discord Developer Portal](https://discord.com/developers/applications).

## Mengundang Bot ke Server

Di Discord Developer Portal:
1. Buka **OAuth2 → URL Generator**.
2. Centang scopes: `bot` dan `applications.commands`.
3. Centang Bot Permissions: `Connect`, `Speak`, `Send Messages`, `Embed Links`, `Use Voice Activity`.
4. Buka URL yang dihasilkan untuk mengundang bot ke server kamu.

## Menjalankan Bot

```bash
source .venv/bin/activate
python3 bot.py
```

## Auto Deploy di VPS (Ubuntu/Debian)

### Cara 1: Setup pertama kali langsung di VPS
```bash
curl -fsSL https://raw.githubusercontent.com/teguh2910/gacha-bot/main/deploy.sh -o deploy.sh
DISCORD_TOKEN="token_bot_kamu" bash deploy.sh
```
Atau jalankan tanpa `DISCORD_TOKEN` dulu, nanti script membuat `.env` agar kamu isi manual lewat `nano ~/gacha-bot/.env`, lalu jalankan ulang `bash ~/gacha-bot/deploy.sh`.

Perintah monitoring systemd:
```bash
sudo systemctl status gacha-bot
sudo journalctl -u gacha-bot -f
sudo systemctl restart gacha-bot
```

### Cara 2: Auto Deploy setiap `git push` (GitHub Actions)
Di GitHub repo → **Settings → Secrets and variables → Actions**, tambahkan:
- `VPS_HOST` — IP/domain VPS
- `VPS_USER` — user SSH (misal `ubuntu` atau `root`)
- `VPS_SSH_KEY` — private key SSH
- `VPS_PORT` *(opsional)* — default `22`
- `VPS_APP_DIR` *(opsional)* — default `$HOME/gacha-bot`

Setiap push ke branch `main`, workflow [.github/workflows/deploy.yml](.github/workflows/deploy.yml) akan otomatis menjalankan `deploy.sh` di VPS (pull kode terbaru, update dependensi, dan restart service).
