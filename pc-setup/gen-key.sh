#!/usr/bin/env bash
# gen-key.sh — génère une clé ed25519 dédiée par PC pour le compte ha-ctl.
#
# Usage : ./gen-key.sh <nom-du-pc>
# Exemple : ./gen-key.sh pc-bureau
#
# Produit :
#   keys/<nom>_ed25519      (clé PRIVÉE → à copier dans /config de HA, chmod 600)
#   keys/<nom>_ed25519.pub  (clé publique → pour install-ha-ctl.sh --pubkey)
#
# La clé privée ne doit JAMAIS être commitée (voir .gitignore).

set -euo pipefail

NAME="${1:?Usage : ./gen-key.sh <nom-du-pc>}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KEY_DIR="$SCRIPT_DIR/../keys"
KEY_FILE="$KEY_DIR/${NAME}_ed25519"

if [[ -f "$KEY_FILE" ]]; then
    echo "⚠️  $KEY_FILE existe déjà. Supprime-le ou choisis un autre nom." >&2
    exit 1
fi

mkdir -p "$KEY_DIR"
ssh-keygen -t ed25519 -a 100 -f "$KEY_FILE" -N "" -C "ha-ctl@${NAME}" >/dev/null
chmod 600 "$KEY_FILE"

PUBKEY="$(cat "${KEY_FILE}.pub")"

echo "✅ Clés générées pour '$NAME'."
echo
echo "1) Copie la clé privée vers Home Assistant (ex. /config/keys/${NAME}_ed25519)."
echo "2) Sur le PC, installe le compte restreint :"
echo "     sudo ./pc-setup/install-ha-ctl.sh --pubkey keys/${NAME}_ed25519.pub --ha-ip <IP-du-serveur-HA>"
echo
echo "Ligne authorized_keys attendue sur le PC (générée automatiquement par l'install) :"
echo "  command=\"/usr/local/sbin/ha-ctl-cmd\",no-pty,no-agent-forwarding,no-X11-forwarding,no-port-forwarding,restrict ${PUBKEY}"
echo
