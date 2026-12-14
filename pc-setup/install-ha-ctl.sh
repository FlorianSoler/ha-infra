#!/usr/bin/env bash
# install-ha-ctl.sh — installe le compte de service restreint "ha-ctl"
# pour le contrôle distant par Home Assistant (WOL + shutdown SSH + métriques).
#
# Usage :
#   sudo ./install-ha-ctl.sh --pubkey <fichier.pub|-> [--ha-ip <IP>] [--no-sshd-hardening]
#
#   --pubkey            : clé publique SSH de HA (fichier, ou "-" pour stdin)
#   --ha-ip             : restreint la clé à cette IP source (optionnel)
#   --no-sshd-hardening : ne touche pas à sshd_config (durcissement désactivé)
#
# Ce script :
#   1. crée l'utilisateur système ha-ctl (sans privilèges)
#   2. installe le wrapper ha-ctl-cmd (liste blanche stricte) et status.py
#   3. installe une règle sudoers EXACTE (systemctl poweroff, rien d'autre)
#   4. écrit authorized_keys avec options restrictives + command= forcé
#   5. (option) durcit sshd_config via un bloc Match en fin de fichier
#
# Idempotent : peut être relancé sans casser l'existant.

set -euo pipefail

PUBKEY_FILE=""
HA_IP=""
SSHD_HARDENING=1
WRAPPER="/usr/local/sbin/ha-ctl-cmd"
STATUS_PY="/usr/local/lib/ha-ctl/status.py"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

log()  { printf '\033[1;32m[ha-ctl]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[ha-ctl]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[ha-ctl]\033[0m %s\n' "$*" >&2; exit 1; }

usage() { grep '^#   ' "$0" | sed 's/^#   //'; exit 1; }

while [[ $# -gt 0 ]]; do
    case "$1" in
        --pubkey)            PUBKEY_FILE="${2:?}"; shift 2 ;;
        --ha-ip)             HA_IP="${2:?}"; shift 2 ;;
        --no-sshd-hardening) SSHD_HARDENING=0; shift ;;
        -h|--help)           usage ;;
        *) die "Option inconnue : $1" ;;
    esac
done

[[ $EUID -eq 0 ]] || die "Ce script doit être lancé en root (sudo)."
[[ -n "$PUBKEY_FILE" ]] || die "Il faut --pubkey <fichier|->."

# --- Lecture de la clé publique ---------------------------------------------
if [[ "$PUBKEY_FILE" == "-" ]]; then
    PUBKEY="$(cat)"
else
    [[ -f "$PUBKEY_FILE" ]] || die "Fichier de clé introuvable : $PUBKEY_FILE"
    PUBKEY="$(cat "$PUBKEY_FILE")"
fi
# Supprime les \r éventuels (fichier édité sous Windows)
PUBKEY="${PUBKEY//$'\r'/}"
# Format attendu : <type> <base64> [commentaire]
if [[ ! $PUBKEY =~ ^(ssh-|ecdsa-|sk-)[A-Za-z0-9._@-]+[[:space:]]+[A-Za-z0-9+/=]+ ]]; then
    die "Clé publique invalide (format attendu : 'ssh-ed25519 AAAA... commentaire')."
fi

# --- 1. Utilisateur système --------------------------------------------------
if id ha-ctl &>/dev/null; then
    log "Utilisateur ha-ctl déjà présent."
else
    useradd --system --shell /bin/sh --home-dir /var/lib/ha-ctl \
            --comment "Home Assistant service account" ha-ctl
    log "Utilisateur ha-ctl créé."
fi

install -d -m 700 -o ha-ctl -g ha-ctl /var/lib/ha-ctl
install -d -m 700 -o ha-ctl -g ha-ctl /var/lib/ha-ctl/.ssh

# --- 2. Wrapper + script de statut ------------------------------------------
[[ -f "$SCRIPT_DIR/ha-ctl-cmd" ]] || die "ha-ctl-cmd absent de $SCRIPT_DIR"
[[ -f "$SCRIPT_DIR/status.py" ]]  || die "status.py absent de $SCRIPT_DIR"

install -m 755 -o root -g root "$SCRIPT_DIR/ha-ctl-cmd" "$WRAPPER"
install -d -m 755 -o root -g root /usr/local/lib/ha-ctl
install -m 755 -o root -g root "$SCRIPT_DIR/status.py" "$STATUS_PY"
log "Wrapper et script de statut installés (propriété root, non modifiables par ha-ctl)."

# --- 3. sudoers : commande exacte uniquement --------------------------------
# Le shutdown via ha-ctl a besoin de sudo (seul privilège accordé).
if ! command -v sudo >/dev/null 2>&1; then
    warn "sudo absent — tentative d'installation (apt)…"
    if command -v apt-get >/dev/null 2>&1; then
        apt-get update -qq
        apt-get install -y -qq sudo \
            || die "sudo absent et installation impossible : 'apt install sudo' puis relance."
    else
        die "sudo absent : installe-le manuellement ('apt install sudo'), le shutdown en dépend."
    fi
fi

# Voie canonique systemd : 'systemctl poweroff' (équivalent de shutdown -h now).
# On évite volontairement le binaire 'shutdown' : sur Debian/Proxmox c'est un
# lien vers systemctl dont le chemin résolu (readlink -f) ne correspond pas à
# la commande invoquée par le wrapper — la règle NOPASSWD ne matcherait jamais.
SYSTEMCTL_BIN="/usr/bin/systemctl"
[[ -x "$SYSTEMCTL_BIN" ]] || die "systemctl introuvable en $SYSTEMCTL_BIN (système sans systemd non géré)."

cat > /etc/sudoers.d/ha-ctl <<EOF
# Compte de service Home Assistant — autorisation EXACTE, aucun argument libre.
# Règle générée par ha-infra/install-ha-ctl.sh
ha-ctl ALL=(root) NOPASSWD: $SYSTEMCTL_BIN poweroff
EOF
chmod 440 /etc/sudoers.d/ha-ctl
visudo -cf /etc/sudoers.d/ha-ctl || { rm -f /etc/sudoers.d/ha-ctl; die "sudoers invalide, annulé."; }
log "sudoers installé : uniquement '$SYSTEMCTL_BIN poweroff'."

# --- 4. authorized_keys restrictif ------------------------------------------
OPTIONS="command=\"$WRAPPER\",no-pty,no-agent-forwarding,no-X11-forwarding,no-port-forwarding,restrict"
[[ -n "$HA_IP" ]] && OPTIONS="from=\"$HA_IP\",$OPTIONS"

AK="/var/lib/ha-ctl/.ssh/authorized_keys"
# Remplace uniquement la ligne gérée pour ha-ctl (idempotent)
touch "$AK"
grep -v "ha-ctl-cmd" "$AK" > "${AK}.tmp" || true
printf '%s %s\n' "$OPTIONS" "$PUBKEY" >> "${AK}.tmp"
mv "${AK}.tmp" "$AK"
chown ha-ctl:ha-ctl "$AK"
chmod 600 "$AK"
log "authorized_keys écrit (options restrictives + command= forcé)."

# --- 5. Durcissement sshd (bloc Match en FIN de fichier) --------------------
if [[ "$SSHD_HARDENING" -eq 1 ]]; then
    SSHD_CONFIG="/etc/ssh/sshd_config"
    MARKER="ha-infra ha-ctl hardening"
    if grep -q "$MARKER" "$SSHD_CONFIG" 2>/dev/null; then
        log "Durcissement sshd déjà présent."
    else
        cp -a "$SSHD_CONFIG" "${SSHD_CONFIG}.bak.ha-infra"
        cat >> "$SSHD_CONFIG" <<EOF

# BEGIN $MARKER
Match User ha-ctl
    AllowTcpForwarding no
    AllowAgentForwarding no
    X11Forwarding no
    PermitTunnel no
    PasswordAuthentication no
    KbdInteractiveAuthentication no
    PermitTTY no
    MaxAuthTries 3
    ClientAliveInterval 30
    ClientAliveCountMax 2
# END $MARKER
EOF
        if sshd -t; then
            systemctl reload ssh 2>/dev/null || systemctl reload sshd
            log "sshd_config durci et rechargé (backup : ${SSHD_CONFIG}.bak.ha-infra)."
        else
            warn "sshd -t en échec, restauration du backup."
            cp -a "${SSHD_CONFIG}.bak.ha-infra" "$SSHD_CONFIG"
        fi
    fi
fi

# --- Résumé ------------------------------------------------------------------
HOSTNAME_SHORT="$(hostname -s)"
cat <<EOF

✅ Installation terminée.

Test depuis le poste HA (avec la clé privée) :
  ssh -i <cle-privee> ha-ctl@$(hostname -I | awk '{print $1}') status
  ssh -i <cle-privee> ha-ctl@$(hostname -I | awk '{print $1}') shutdown

Pense aussi à activer le Wake-on-LAN :  sudo ./enable-wol.sh

EOF
