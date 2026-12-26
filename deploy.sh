#!/usr/bin/env bash
set -euo pipefail

APP_NAME="gacha-bot"
REPO_URL="${REPO_URL:-https://github.com/teguh2910/gacha-bot.git}"
BRANCH="${BRANCH:-main}"
APP_DIR="${APP_DIR:-$HOME/${APP_NAME}}"
SERVICE_NAME="${SERVICE_NAME:-${APP_NAME}}"
RUN_USER="${RUN_USER:-$(id -un)}"

echo "=== Deploy ${APP_NAME} ==="
echo "Direktori : ${APP_DIR}"
echo "Branch    : ${BRANCH}"
echo "User      : ${RUN_USER}"

# 1. Install dependensi sistem (Ubuntu/Debian)
if command -v apt-get >/dev/null 2>&1; then
  SUDO=""
  if [ "$(id -u)" -ne 0 ]; then
    SUDO="sudo"
  fi
  echo "[1/5] Memastikan paket sistem terinstal..."
  $SUDO apt-get update -qq
  $SUDO apt-get install -y -qq git python3 python3-venv python3-pip ffmpeg libopus0
else
  echo "[1/5] Bukan Debian/Ubuntu, pastikan git, python3, ffmpeg, dan libopus sudah terinstal."
fi

# 2. Clone atau update repository
echo "[2/5] Mengambil kode terbaru..."
if [ -d "${APP_DIR}/.git" ]; then
  git -C "${APP_DIR}" fetch origin "${BRANCH}"
  git -C "${APP_DIR}" checkout "${BRANCH}"
  git -C "${APP_DIR}" pull --ff-only origin "${BRANCH}"
else
  mkdir -p "$(dirname "${APP_DIR}")"
  git clone --branch "${BRANCH}" "${REPO_URL}" "${APP_DIR}"
fi

# 3. Setup virtual environment & install Python packages
echo "[3/5] Menyiapkan virtual environment & dependensi Python..."
if [ ! -d "${APP_DIR}/.venv" ]; then
  python3 -m venv "${APP_DIR}/.venv"
fi
"${APP_DIR}/.venv/bin/pip" install --upgrade pip -q
"${APP_DIR}/.venv/bin/pip" install -r "${APP_DIR}/requirements.txt" -q

# 4. Pastikan file .env tersedia
echo "[4/5] Memeriksa file .env..."
if [ ! -f "${APP_DIR}/.env" ]; then
  if [ -n "${DISCORD_TOKEN:-}" ]; then
    cat > "${APP_DIR}/.env" <<EOF
DISCORD_TOKEN=${DISCORD_TOKEN}
COMMAND_PREFIX=${COMMAND_PREFIX:-!}
EOF
    chmod 600 "${APP_DIR}/.env"
    echo "File .env dibuat dari environment variable DISCORD_TOKEN."
  else
    cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
    chmod 600 "${APP_DIR}/.env"
    echo ""
    echo "PERHATIAN: File ${APP_DIR}/.env belum berisi token bot."
    echo "Edit dulu file tersebut:"
    echo "  nano ${APP_DIR}/.env"
    echo "Lalu jalankan ulang:"
    echo "  bash ${APP_DIR}/deploy.sh"
    exit 1
  fi
fi

# 5. Setup & restart systemd service
echo "[5/5] Menyiapkan systemd service (${SERVICE_NAME}.service)..."
SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  SUDO="sudo"
fi

if command -v systemctl >/dev/null 2>&1; then
  SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"
  $SUDO tee "${SERVICE_FILE}" >/dev/null <<EOF
[Unit]
Description=GachaMusic Discord Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
EnvironmentFile=${APP_DIR}/.env
ExecStart=${APP_DIR}/.venv/bin/python -u ${APP_DIR}/bot.py
Restart=always
RestartSec=5
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

  $SUDO systemctl daemon-reload
  $SUDO systemctl enable "${SERVICE_NAME}" >/dev/null
  $SUDO systemctl restart "${SERVICE_NAME}"
  echo ""
  echo "Selesai! Bot sudah dijalankan via systemd."
  echo "Cek status : sudo systemctl status ${SERVICE_NAME}"
  echo "Lihat log  : sudo journalctl -u ${SERVICE_NAME} -f"
else
  echo "systemctl tidak ditemukan. Jalankan manual dengan:"
  echo "  cd ${APP_DIR} && .venv/bin/python -u bot.py"
fi
