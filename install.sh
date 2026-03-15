#!/usr/bin/env bash
# ============================================================
# Mobile SaaS Builder — Script d'installation
# Testé sur : macOS 13+, Ubuntu 22.04
# Usage : chmod +x install.sh && ./install.sh
# ============================================================

set -e
RESET='\033[0m'; BOLD='\033[1m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; RED='\033[0;31m'; BLUE='\033[0;34m'
ok()   { echo -e "${GREEN}✅ $1${RESET}"; }
warn() { echo -e "${YELLOW}⚠️  $1${RESET}"; }
err()  { echo -e "${RED}❌ $1${RESET}"; exit 1; }
info() { echo -e "${BLUE}→  $1${RESET}"; }

echo -e "\n${BOLD}=================================================${RESET}"
echo -e "${BOLD}   Mobile SaaS Builder — Installation${RESET}"
echo -e "${BOLD}=================================================${RESET}\n"

OS="$(uname -s)"

# ── 1. Python 3.11+ ─────────────────────────────────────────
info "Vérification Python..."
PYTHON=$(command -v python3.11 || command -v python3.12 || command -v python3 || true)
if [ -z "$PYTHON" ]; then
  err "Python 3.11+ requis. Installer via https://python.org ou 'brew install python@3.11'"
fi
PYVER=$($PYTHON --version 2>&1 | awk '{print $2}')
PYMAJ=$(echo $PYVER | cut -d. -f1)
PYMIN=$(echo $PYVER | cut -d. -f2)
if [ "$PYMAJ" -lt 3 ] || ([ "$PYMAJ" -eq 3 ] && [ "$PYMIN" -lt 10 ]); then
  err "Python 3.10+ requis, trouvé $PYVER"
fi
ok "Python $PYVER ($PYTHON)"

# ── 2. Node.js 20+ ──────────────────────────────────────────
info "Vérification Node.js..."
if ! command -v node &>/dev/null; then
  err "Node.js 20+ requis. Installer via https://nodejs.org ou 'brew install node'"
fi
NODEVER=$(node --version | sed 's/v//')
NODEMAJ=$(echo $NODEVER | cut -d. -f1)
if [ "$NODEMAJ" -lt 20 ]; then
  err "Node.js 20+ requis, trouvé $NODEVER"
fi
ok "Node.js $NODEVER"

# ── 3. Claude Code CLI ──────────────────────────────────────
info "Vérification Claude Code CLI..."
if command -v claude &>/dev/null; then
  ok "Claude Code CLI $(claude --version 2>/dev/null | head -1)"
else
  info "Installation de Claude Code CLI..."
  npm install -g @anthropic-ai/claude-code
  ok "Claude Code CLI installé"
fi

# ── 4. GitHub CLI ───────────────────────────────────────────
info "Vérification GitHub CLI..."
if command -v gh &>/dev/null; then
  ok "GitHub CLI $(gh --version | head -1)"
else
  info "Installation de GitHub CLI..."
  if [ "$OS" = "Darwin" ]; then
    brew install gh
  elif [ "$OS" = "Linux" ]; then
    type -p curl >/dev/null || sudo apt install -y curl
    curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
      | sudo dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
      | sudo tee /etc/apt/sources.list.d/github-cli.list > /dev/null
    sudo apt update && sudo apt install -y gh
  else
    warn "OS non supporté pour gh auto-install. Installer manuellement : https://cli.github.com"
  fi
  ok "GitHub CLI installé"
fi

# ── 5. Supabase CLI ─────────────────────────────────────────
info "Vérification Supabase CLI..."
if command -v supabase &>/dev/null; then
  ok "Supabase CLI $(supabase --version)"
else
  info "Installation de Supabase CLI..."
  if [ "$OS" = "Darwin" ]; then
    brew install supabase/tap/supabase
  elif [ "$OS" = "Linux" ]; then
    SUPABASE_VERSION=$(curl -s https://api.github.com/repos/supabase/cli/releases/latest | grep tag_name | cut -d '"' -f4)
    curl -Lo /tmp/supabase.tar.gz \
      "https://github.com/supabase/cli/releases/download/${SUPABASE_VERSION}/supabase_linux_amd64.tar.gz"
    sudo tar -xzf /tmp/supabase.tar.gz -C /usr/local/bin supabase
    rm /tmp/supabase.tar.gz
  fi
  ok "Supabase CLI installé"
fi

# ── 6. Expo CLI ─────────────────────────────────────────────
info "Vérification Expo CLI..."
if npx expo --version &>/dev/null 2>&1; then
  ok "Expo CLI $(npx expo --version)"
else
  info "Installation de Expo CLI..."
  npm install -g @expo/cli eas-cli
  ok "Expo CLI installé"
fi

# ── 7. Python venv + dépendances ────────────────────────────
info "Configuration de l'environnement Python..."
if [ ! -d ".venv" ]; then
  $PYTHON -m venv .venv
  ok "Virtualenv .venv créé"
fi

source .venv/bin/activate
pip install --upgrade pip -q
pip install -r requirements.txt -q
ok "Dépendances Python installées"

# ── 8. Fichier .env ─────────────────────────────────────────
if [ ! -f ".env" ]; then
  cp .env.example .env
  warn ".env créé depuis .env.example — remplir les valeurs avant de lancer le builder"
else
  ok ".env déjà présent"
fi

# ── 9. Authentifications ────────────────────────────────────
echo ""
echo -e "${BOLD}── Vérification des authentifications ──${RESET}"

# Claude Code
if claude --print "OK" &>/dev/null 2>&1; then
  ok "Claude Code authentifié"
else
  warn "Claude Code non authentifié → lancer : claude login"
fi

# GitHub CLI
if gh auth status &>/dev/null 2>&1; then
  ok "GitHub CLI authentifié"
else
  warn "GitHub CLI non authentifié → lancer : gh auth login"
fi

# Supabase
if supabase projects list &>/dev/null 2>&1; then
  ok "Supabase CLI authentifié"
else
  warn "Supabase CLI non authentifié → lancer : supabase login"
fi

# ── 10. Clé SSH ─────────────────────────────────────────────
echo ""
echo -e "${BOLD}── Setup SSH pour le serveur ──${RESET}"
KEY="$HOME/.ssh/id_ed25519"
if [ ! -f "$KEY" ]; then
  info "Génération d'une clé SSH ed25519..."
  ssh-keygen -t ed25519 -C "mobile-saas-builder" -f "$KEY" -N ""
  ok "Clé SSH générée : $KEY"
else
  ok "Clé SSH existante : $KEY"
fi

# ── Résumé ──────────────────────────────────────────────────
echo ""
echo -e "${BOLD}=================================================${RESET}"
echo -e "${BOLD}   Installation laptop terminée !${RESET}"
echo -e "${BOLD}=================================================${RESET}"
echo ""
echo -e "${BOLD}Étapes suivantes :${RESET}"
echo ""
echo -e "  ${BOLD}1. Sur ce laptop :${RESET}"
echo "     → Remplir .env  (ANTHROPIC_API_KEY, GITHUB_TOKEN, SUPABASE_ACCESS_TOKEN)"
echo "     → claude login   (si non fait)"
echo "     → gh auth login  (si non fait)"
echo ""
echo -e "  ${BOLD}2. Autoriser SSH vers le serveur :${RESET}"
echo "     ssh-copy-id -i $KEY.pub USER@IP_DU_SERVEUR"
echo ""
echo -e "  ${BOLD}3. Configurer l'IP du serveur :${RESET}"
echo "     Éditer builder/config/hosts.yaml → host, user, key_path"
echo ""
echo -e "  ${BOLD}4. Sur le serveur (PC fixe), installer :${RESET}"
echo "     git clone <ce_repo> ~/mobile-saas-builder"
echo "     cd ~/mobile-saas-builder"
echo "     python3 -m venv .venv && source .venv/bin/activate"
echo "     pip install -r requirements.txt"
echo "     npm install -g @anthropic-ai/claude-code @expo/cli supabase"
echo "     claude login  &&  supabase login"
echo "     cp .env.example .env  # remplir GITHUB_TOKEN, SUPABASE_ACCESS_TOKEN"
echo ""
echo -e "  ${BOLD}5. Vérification finale (laptop) :${RESET}"
echo "     source .venv/bin/activate && python builder/main.py check"
echo ""
