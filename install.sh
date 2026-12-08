#!/bin/bash
# Mac Cash Machine — installe la Clip Factory sur ton Mac (Apple Silicon).
# Relançable sans risque : il saute ce qui est déjà en place.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
CF="$HOME/Movies/ClipFactory"
LABEL="com.cashmachine.clipfactory"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
step() { printf "\n\033[1;33m▶ %s\033[0m\n" "$1"; }

[ "$(uname)" = "Darwin" ] || { echo "Ce script est fait pour macOS."; exit 1; }

step "Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  if [ -x /opt/homebrew/bin/brew ]; then eval "$(/opt/homebrew/bin/brew shellenv)"
  else /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
       eval "$(/opt/homebrew/bin/brew shellenv)"; fi
fi
grep -q 'brew shellenv' "$HOME/.zprofile" 2>/dev/null || echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> "$HOME/.zprofile"
BREW="$(brew --prefix)"

step "Outils vidéo (ffmpeg, yt-dlp, Python 3.12)"
brew install ffmpeg yt-dlp python@3.12 >/dev/null || brew upgrade ffmpeg yt-dlp >/dev/null || true

step "Environnement Python"
PY312="$BREW/opt/python@3.12/bin/python3.12"
[ -x "$ROOT/.venv/bin/python" ] || "$PY312" -m venv "$ROOT/.venv"
"$ROOT/.venv/bin/pip" install -q --upgrade pip
"$ROOT/.venv/bin/pip" install -q -r "$ROOT/requirements.txt"

step "Sons, emojis iPhone, police, détecteur de visages"
"$ROOT/.venv/bin/python" "$ROOT/clipfactory/viral_edit.py" setup "$ROOT/assets"

step "Modèle de transcription (≈ 500 Mo, une seule fois)"
"$ROOT/.venv/bin/python" -c "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')"

step "Dossiers ~/Movies/ClipFactory"
mkdir -p "$CF/inbox/gameplay" "$CF/inbox/split" "$CF/a-poster" "$CF/traites/erreurs" "$CF/.work" "$CF/.logs"
[ -f "$CF/config.json" ] || cp "$ROOT/config.json" "$CF/config.json"
[ -f "$CF/inbox/liens.txt" ] || printf "# Un lien YouTube/TikTok/Twitch par ligne. Option : une plage, ex.\n# https://youtube.com/watch?v=XXXX 1:02:30-1:09:00\n" > "$CF/inbox/liens.txt"
[ -f "$CF/inbox/split/liens.txt" ] || printf "# Liens YouTube pour le format split-screen (histoire en haut + satisfaisant en bas).\n# Un lien par ligne. Option : une plage, ex. https://youtube.com/watch?v=XXXX 12:30-20:00\n" > "$CF/inbox/split/liens.txt"

step "Claude Code (choisit les moments et écrit les titres avec ton abo Pro)"
if ! command -v claude >/dev/null 2>&1 && [ ! -x "$HOME/.local/bin/claude" ]; then
  curl -fsSL https://claude.ai/install.sh | bash || echo "⚠️  Claude Code pas installé : la factory marchera quand même (choix automatique)."
fi

step "Commande « clip »"
chmod +x "$ROOT/bin/clip"
ln -sf "$ROOT/bin/clip" "$BREW/bin/clip"
# zsh prend le « ? » des liens YouTube pour un joker : clip marche sans guillemets
grep -q "alias clip='noglob clip'" "$HOME/.zshrc" 2>/dev/null || echo "alias clip='noglob clip'" >> "$HOME/.zshrc"

step "Agent automatique (surveille l'inbox en tâche de fond)"
mkdir -p "$HOME/Library/LaunchAgents"
sed -e "s#__ROOT__#$ROOT#g" -e "s#__HOME__#$HOME#g" -e "s#__BREW__#$BREW#g" \
    "$ROOT/launchd/$LABEL.plist" > "$PLIST"
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST" 2>/dev/null || { sleep 2; launchctl bootstrap "gui/$(id -u)" "$PLIST" || echo "⚠️  Agent auto pas lancé : tape « clip start »."; }

step "Publication auto TikTok + YouTube (Buffer)"
if [ -t 0 ] && ! grep -q '"buffer_api_key": "[^"]' "$CF/config.json" 2>/dev/null; then
  "$ROOT/.venv/bin/python" "$ROOT/clipfactory/autopost.py" connecter || echo "Plus tard : clip connecter"
else
  echo "OK (ou plus tard : clip connecter)"
fi

open "$CF" 2>/dev/null || true
cat <<EOF

✅ Clip Factory installée.

  • Glisse une vidéo dans  ~/Movies/ClipFactory/inbox            (vidéo avec visages / talk)
                     ou    ~/Movies/ClipFactory/inbox/gameplay   (sessions de jeu, ex. Rob Run)
                     ou    ~/Movies/ClipFactory/inbox/split      (histoire en haut + satisfaisant en bas)
  • Ou colle des liens dans ~/Movies/ClipFactory/inbox/liens.txt
  • Ou tape :  clip https://youtube.com/watch?v=...
  → les clips arrivent dans ~/Movies/ClipFactory/a-poster (+ légende .txt) avec une notif.

Dernière étape (1 fois) : tape  claude  puis connecte-toi avec ton compte Claude Pro.
EOF
