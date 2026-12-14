#!/usr/bin/env bash
# enable-wol.sh — active et rend persistant le Wake-on-LAN.
#
# Usage : sudo ./enable-wol.sh [--iface <iface>] [--apply]
#
#   --iface : force l'interface (défaut : celle de la route par défaut)
#   --apply : applique réellement la persistance (sinon : mode diagnostic/affect)
#
# Gère : Proxmox/ifupdown2, NetworkManager, fallback service systemd.

set -euo pipefail

IFACE=""
APPLY=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --iface) IFACE="${2:?}"; shift 2 ;;
        --apply) APPLY=1; shift ;;
        *) echo "Option inconnue : $1" >&2; exit 1 ;;
    esac
done

[[ $EUID -eq 0 ]] || { echo "Lancer en root (sudo)."; exit 1; }

command -v ethtool >/dev/null || { echo "ethtool manquant : apt install ethtool"; exit 1; }

# Interface par défaut
if [[ -z "$IFACE" ]]; then
    IFACE="$(ip -4 route show default | awk '{print $5; exit}')"
fi
[[ -n "$IFACE" ]] || { echo "Interface introuvable, précise --iface."; exit 1; }
echo "Interface : $IFACE"

# État actuel
echo "État Wake-on actuel :"
ethtool "$IFACE" | grep -i "wake-on" || echo "  (non supporté ?)"

if ! ethtool "$IFACE" | grep -qi "supports-wake-on.*:.*g\|wake-on.*:.*g\|supports wake-on.*g"; then
    echo "⚠️  Cette interface ne semble pas supporter 'wol g' (magic packet)."
    echo "   Vérifie aussi dans le BIOS/UEFI (souvent 'Wake on LAN' / 'PCIe Wake')."
fi

# --- Détection du gestionnaire réseau ---------------------------------------
if command -v pveversion >/dev/null 2>&1 && [[ -f /etc/network/interfaces ]]; then
    echo "Environnement : Proxmox / ifupdown2"
    LINE="    post-up /sbin/ethtool -s $IFACE wol g"
    if grep -q "wol g" /etc/network/interfaces; then
        echo "Persistance déjà présente dans /etc/network/interfaces."
    else
        echo "Ajoute cette ligne dans la stanza de l'interface '$IFACE' :"
        echo "$LINE"
        if [[ "$APPLY" -eq 1 ]]; then
            cp -a /etc/network/interfaces /etc/network/interfaces.bak.ha-infra
            # Insère post-up dans la stanza 'iface <IFACE> inet ...'
            awk -v iface="$IFACE" -v line="$LINE" '
                $1 == "iface" && $2 == iface { print; print line; next }
                { print }
            ' /etc/network/interfaces.bak.ha-infra > /etc/network/interfaces
            echo "→ Ligne ajoutée (backup : /etc/network/interfaces.bak.ha-infra)."
            echo "→ Vérifie avec : cat /etc/network/interfaces"
        fi
    fi
elif command -v nmcli >/dev/null 2>&1 && nmcli -t -f STATE general 2>/dev/null | grep -q "connected\|connecting"; then
    echo "Environnement : NetworkManager"
    CONN="$(nmcli -t -f NAME,DEVICE connection show --active | awk -F: -v i="$IFACE" '$2==i {print $1; exit}')"
    if [[ -z "$CONN" ]]; then
        echo "⚠️  Aucune connexion NM active sur $IFACE."
    else
        echo "Connexion NM : $CONN"
        CURRENT="$(nmcli -g 802-3-ethernet.wake-on-lan connection show "$CONN")"
        echo "Wake-on-LAN actuel : ${CURRENT:-non défini}"
        if [[ "$APPLY" -eq 1 ]]; then
            nmcli connection modify "$CONN" 802-3-ethernet.wake-on-lan magic
            echo "→ Appliqué (magic). Vérifie : nmcli -g 802-3-ethernet.wake-on-lan connection show \"$CONN\""
        else
            echo "→ Relance avec --apply pour configurer : nmcli connection modify \"$CONN\" 802-3-ethernet.wake-on-lan magic"
        fi
    fi
else
    echo "Environnement : pas de NM détecté → fallback service systemd"
    if [[ "$APPLY" -eq 1 ]]; then
        cat > /etc/systemd/system/ha-wol.service <<EOF
[Unit]
Description=Wake-on-LAN pour $IFACE (ha-infra)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/sbin/ethtool -s $IFACE wol g
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
        systemctl daemon-reload
        systemctl enable --now ha-wol.service
        echo "→ Service ha-wol.service installé et activé."
    else
        echo "→ Relance avec --apply pour installer un service systemd oneshot."
    fi
fi

# Activation immédiate (non persistante, pour tester tout de suite)
ethtool -s "$IFACE" wol g 2>/dev/null && echo "WOL activé immédiatement sur $IFACE." || true
echo "N'oublie pas : BIOS/UEFI → 'Wake on LAN' / 'Power On By PCI-E' activé."
