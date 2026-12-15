# ha-infra — Contrôle des PC depuis Home Assistant

Allumage **Wake-on-LAN**, extinction **SSH sécurisée** (compte de service
restreint dédié), et monitoring **CPU / RAM / GPU / disque / puissance (W)**
affichés dans une carte Home Assistant ergonomique.

Cibles : **Proxmox VE** et **Debian** (tout Linux). HA installé en **Docker**.

```
ha-infra/
├── pc-setup/                  scripts à déployer sur CHAQUE PC
│   ├── gen-key.sh             génère une clé ed25519 dédiée par PC
│   ├── install-ha-ctl.sh      installe le compte restreint ha-ctl
│   ├── enable-wol.sh          active et persiste le Wake-on-LAN
│   ├── ha-ctl-cmd             wrapper : liste blanche stricte (status|shutdown)
│   └── status.py              métriques lecture seule (JSON)
├── custom_components/
│   └── ha_pc_remote/          intégration HA (WOL + SSH + capteurs)
├── ha/dashboards/pc_control.yaml   carte button-card (1 ligne à changer par PC)
└── keys/                      clés privées (JAMAIS dans git)
```

---

## 1. Principe de sécurité (le compte `ha-ctl`)

Le PC n'expose **qu'un compte ultra-restreint** à HA :

| Couche | Mesure |
|---|---|
| Utilisateur | `ha-ctl`, compte système **sans privilèges** |
| Authentification | **clé ed25519 dédiée à HA**, une par PC, privée stockée uniquement côté HA |
| `authorized_keys` | `command="/usr/local/sbin/ha-ctl-cmd"` forcé + `no-pty`, `no-agent-forwarding`, `no-X11-forwarding`, `no-port-forwarding`, `restrict` (+ option `from="<IP HA>"`) |
| Wrapper | n'accepte que **2 commandes** : `status` (métriques lecture seule) et `shutdown`. Tout le reste est refusé **et journalisé** (`logger`, visible dans `journalctl -t ha-ctl-cmd`) |
| sudo | **une seule ligne exacte** : `ha-ctl ALL=(root) NOPASSWD: /usr/bin/systemctl poweroff`. Aucun argument libre, aucun autre binaire |
| sshd | bloc `Match User ha-ctl` en fin de `sshd_config` : pas de forwarding, pas de tunnel, pas de mot de passe, `MaxAuthTries 3` |
| Shell | jamais de PTY, commande forcée → **impossible d'obtenir un shell** |

Résultat : même avec la clé privée, on ne peut **que** éteindre le PC et lire
des métriques. Pas d'écriture, pas de pivot, pas de tunnel.

---

## 2. Mise en place d'un PC (Proxmox ou Debian)

### 2.1 Générer la clé (côté poste d'admin, ou directement sur le serveur HA)

```bash
./pc-setup/gen-key.sh pc-bureau
# → keys/pc-bureau_ed25519      (privée, chmod 600)
# → keys/pc-bureau_ed25519.pub  (publique)
```

Copiez la **clé privée** dans la config HA, par exemple
`/config/keys/pc-bureau_ed25519` (chmod 600). Elle n'est jamais commitée.

### 2.2 Installer le compte restreint (sur le PC)

```bash
scp -r pc-setup/ pc-bureau_ed25519.pub ha-ctl@pc-bureau:...   # ou via USB/scp root
sudo ./install-ha-ctl.sh --pubkey pc-bureau_ed25519.pub --ha-ip <IP-du-serveur-HA>
```

Le script est **idempotent** (relançable) et fait des backups avant de toucher
à `sshd_config` et `sudoers` (validés par `visudo -cf` / `sshd -t`).

### 2.3 Activer le Wake-on-LAN (sur le PC)

```bash
sudo ./enable-wol.sh          # diagnostic
sudo ./enable-wol.sh --apply  # applique la persistance
```

- **Proxmox / ifupdown2** : ajoute `post-up /sbin/ethtool -s <iface> wol g`
  dans `/etc/network/interfaces` (backup automatique).
- **NetworkManager** : `nmcli connection modify <conn> 802-3-ethernet.wake-on-lan magic`.
- **Autre** : installe un service systemd oneshot `ha-wol.service`.

⚠️ **BIOS/UEFI** : activer « Wake on LAN » / « Power On By PCI-E » (et désactiver
le « Fast Boot » / ErP s'il empêche le réveil).

### 2.4 Vérifier

Depuis le serveur HA (ou tout poste avec la clé privée) :

```bash
ssh -i keys/pc-bureau_ed25519 ha-ctl@<IP-du-PC> status      # → JSON
ssh -i keys/pc-bureau_ed25519 ha-ctl@<IP-du-PC> shutdown    # éteint !
ssh -i keys/pc-bureau_ed25519 ha-ctl@<IP-du-PC> "rm -rf /"  # → refusé + journalisé
```

---

## 3. Installation dans Home Assistant (Docker)

### 3.1 Récupérer l'intégration

**Option A — HACS** (vous avez déjà HACS) :
1. HACS → ⋮ → **Custom repositories**
2. URL : votre dépôt `ha-infra` (ou chemin local), catégorie **Integration**
3. Installer **PC Remote (WOL + SSH)** → redémarrer HA.

**Option B — copie manuelle** :
```bash
cp -r custom_components/ha_pc_remote /config/custom_components/
```
Redémarrer HA. La dépendance `asyncssh` est installée automatiquement au
démarrage (manifest.json).

### 3.2 ⚠️ Wake-on-LAN et Docker (bridge)

Les magic packets sont des **broadcasts UDP**. En réseau Docker **bridge**,
ils peuvent ne pas quitter le conteneur. Deux solutions :

1. **Recommandé** : passer le conteneur en `network_mode: host`
   (docker-compose : `network_mode: host`, et retirer `ports:`).
2. Ou vérifier que le bridge transmet bien les broadcasts (macvlan…).

L'intégration envoie le magic packet **aux deux broadcast** (global
`255.255.255.255` **et** broadcast du sous-réseau de l'hôte) pour maximiser
les chances. Le reste (SSH, sonde TCP) fonctionne quel que soit le mode réseau.

### 3.3 Ajouter un PC (interface HA)

**Paramètres → Appareils et services → Ajouter une intégration → « PC Remote (WOL + SSH) »**

| Champ | Valeur |
|---|---|
| Nom du PC | ex. `PC Bureau` |
| Adresse IP | ex. `192.168.1.50` |
| Adresse MAC | pour le WOL (`ip link` sur le PC) |
| Utilisateur SSH | `ha-ctl` (défaut) |
| Port SSH | `22` |
| Clé SSH privée | chemin **dans la config HA**, ex. `keys/pc-bureau_ed25519` |
| Intervalle | 60 s par défaut (min 30) |
| Capteur de puissance | optionnel — voir §4 |

Entités créées (exemple « PC Bureau ») :
`binary_sensor.pc_bureau_en_ligne` (sonde connectivité),
`sensor.pc_bureau_etat` (`allume` / `eteint` / `inconnu` — indicateur
d'état textuel, pratique pour automations et voix), `sensor.pc_bureau_cpu`,
`…_ram`, `…_disque`, `…_gpu`, `…_puissance`, `button.pc_bureau_allumer_wol`,
`button.pc_bureau_eteindre_ssh`.

---

## 4. Puissance en watts (prise connectée OpenBeken)

Vous avez une **prise Zigbee/MQTT OpenBeken**. Deux cas :

- **La prise mesure la puissance** (capteur d'énergie) : elle crée un
  `sensor.*_puissance` / `sensor.*_energy` dans HA. Renseignez ce capteur dans
  le champ **« Capteur de puissance »** de l'intégration (ou via Options).
  L'entité `sensor.<pc>_puissance` reflétera alors la valeur de la prise.
- **Pas de prise / portable** : l'intégration lit automatiquement la
  **batterie ACPI** (`/sys/class/power_supply`) via SSH → watts instantanés.

> Astuce : si la prise ne fournit pas de capteur de puissance exploitable,
> vous pouvez l'ajouter vous-même dans HA (capteur MQTT/template) puis le
> référencer ici.

---

## 5. Carte dashboard (une seule ligne par PC)

Voir `ha/dashboards/pc_control.yaml`. Prérequis : **Button Card** (HACS).

La carte dérive **tout** depuis une seule entité d'ancrage — pour ajouter un
PC, dupliquez le bloc et ne changez que cette ligne :

```yaml
entity: binary_sensor.pc_bureau_en_ligne   # ← seule modification par PC
```

Le nom, l'état (allumé/éteint/inconnu, colorisé), CPU / RAM / Disque / GPU /
Watts et les actions sont calculés automatiquement à partir du slug
(`pc_bureau` → `sensor.pc_bureau_cpu`, `button.pc_bureau_allumer_wol`, …).

Interactions :
- **Appui simple** → confirmation puis Wake-on-LAN (PC éteint) ou extinction
  SSH (PC allumé). Jamais d'extinction accidentelle.
- **Appui long** → fiche détails de l'entité (historique, attributs).

Les boutons `button.<pc>_allumer_wol` / `button.<pc>_eteindre_ssh` existent
quand même et restent utilisables par voix/automatisation ; l'extinction SSH
reste indisponible tant que le PC est éteint (géré par l'intégration).

---

## 6. Dépannage

| Symptôme | Piste |
|---|---|
| WOL ne réveille pas | BIOS (Wake on LAN / ErP), `ethtool <iface>` → `Wake-on: g`, réseau Docker bridge (§3.2) |
| `status` échoue | clé correcte ? `ha-ctl` autorisé ? wrapper en place ? `journalctl -t ha-ctl-cmd` |
| `shutdown` ne fait rien | vérifiez la ligne sudoers : `sudo -l -U ha-ctl` ne doit montrer que `/usr/bin/systemctl poweroff` |
| GPU absent | NVIDIA → `nvidia-smi` installé ? AMD → `/sys/class/drm/*/device/gpu_busy_percent` ? |
| Puissance = — | ni prise configurée ni batterie détectée (PC de bureau sans batterie) |
| Entités « indisponibles » | PC éteint → normal (sonde TCP hors service) |

## 7. Audit

Chaque commande reçue par le wrapper est journalisée :
```bash
journalctl -t ha-ctl-cmd -f
```
