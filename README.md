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
