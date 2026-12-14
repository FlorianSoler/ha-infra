"""Logique bas niveau : Wake-on-LAN, sonde TCP, exécution SSH via asyncssh."""
from __future__ import annotations

import asyncio
import ipaddress
import socket
import struct
from typing import Any

from .const import CMD_SHUTDOWN, CMD_STATUS

# NB : asyncssh est importé paresseusement dans run_command() pour que le
# package (et donc le config flow) se charge même avant l'installation de la
# dépendance déclarée dans manifest.json.


def _mac_to_bytes(mac: str) -> bytes:
    """Convertit 'AA:BB:CC:DD:EE:FF' ou 'aa-bb-...' en 6 octets."""
    cleaned = mac.replace(":", "").replace("-", "").replace(".", "")
    if len(cleaned) != 12:
        raise ValueError(f"Adresse MAC invalide : {mac}")
    return bytes.fromhex(cleaned)


def build_magic_packet(mac: str) -> bytes:
    """Construit un magic packet WOL (6x 0xFF + 16x MAC)."""
    mac_bytes = _mac_to_bytes(mac)
    return b"\xff" * 6 + mac_bytes * 16


def _subnet_broadcast(host: str, netmask: str = "255.255.255.0") -> str:
    """Adresse de broadcast du sous-réseau de l'hôte (aide au WOL en bridge)."""
    try:
        iface = ipaddress.ip_interface(f"{host}/{netmask}")
        return str(iface.network.broadcast_address)
    except ValueError:
        return "255.255.255.255"


async def send_wol(mac: str, host_hint: str | None = None) -> None:
    """Envoie un magic packet WOL en UDP broadcast (port 9 et 7).

    Envoie vers le broadcast global ET le broadcast du sous-réseau de l'hôte
    (utile quand HA tourne en Docker bridge).
    """
    packet = build_magic_packet(mac)
    targets = {"255.255.255.255"}
    if host_hint:
        targets.add(_subnet_broadcast(host_hint))

    loop = asyncio.get_running_loop()

    def _send() -> None:
        for target in targets:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.settimeout(2)
                for port in (9, 7):
                    try:
                        sock.sendto(packet, (target, port))
                    except OSError:
                        pass

    await loop.run_in_executor(None, _send)


async def tcp_probe(host: str, port: int, timeout: float = 5.0) -> bool:
    """Sonde TCP simple : True si le port répond (PC allumé et joignable)."""
    try:
        _, writer = await asyncio.wait_for(
            asyncio.open_connection(host, port), timeout=timeout
        )
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass
        return True
    except Exception:
        return False


class SSHError(Exception):
    """Erreur d'exécution SSH."""


class SSHDisconnect(SSHError):
    """Connexion SSH perdue ou timeout (souvent : la machine s'éteint)."""


async def run_command(
    host: str,
    port: int,
    user: str,
    key_path: str,
    command: str,
    timeout: float = 15.0,
) -> str:
    """Exécute une commande via SSH (asyncssh) et renvoie stdout.

    Lève SSHError en cas d'échec. N'utilise pas de known_hosts (réseau local
    de confiance) — voir README pour durcir avec une known_hosts si souhaité.
    """
    import asyncssh

    client_kwargs: dict[str, Any] = {
        "host": host,
        "port": port,
        "username": user,
        "client_keys": [key_path],
        "known_hosts": None,
        "connect_timeout": timeout,
    }
    try:
        async with asyncssh.connect(**client_kwargs) as conn:
            result = await asyncio.wait_for(
                conn.run(command, check=False), timeout=timeout
            )
    except asyncio.TimeoutError as err:
        raise SSHDisconnect(f"Timeout SSH vers {host}") from err
    except (asyncssh.ConnectionLost, asyncssh.DisconnectError) as err:
        raise SSHDisconnect(f"Connexion SSH perdue vers {host} : {err}") from err
    except asyncssh.Error as err:
        raise SSHError(f"Erreur SSH vers {host} : {err}") from err
    except OSError as err:
        # ex. ConnectionRefusedError : hôte joignable mais sshd absent/fermé
        raise SSHError(f"Erreur réseau vers {host} : {err}") from err

    if result.exit_status not in (0, None):
        raise SSHError(
            f"Commande '{command}' a échoué (exit {result.exit_status}) : "
            f"{(result.stderr or '').strip()}"
        )
    return (result.stdout or "").strip()


async def get_status(host: str, port: int, user: str, key_path: str) -> dict:
    """Récupère et parse le JSON de métriques du PC."""
    import json

    raw = await run_command(host, port, user, key_path, CMD_STATUS)
    try:
        return json.loads(raw)
    except json.JSONDecodeError as err:
        raise SSHError(f"Réponse status invalide de {host} : {raw[:200]}") from err


async def shutdown(host: str, port: int, user: str, key_path: str) -> None:
    """Déclenche l'extinction via le compte restreint.

    Ne tolère que la coupure de connexion liée à l'extinction de la machine
    (SSHDisconnect). Les vrais échecs (authentification, sudo refusé, exit ≠ 0)
    sont remontés pour être visibles dans les logs HA au lieu d'un échec muet.
    """
    try:
        await run_command(host, port, user, key_path, CMD_SHUTDOWN, timeout=10)
    except SSHDisconnect:
        # La machine s'éteint : la connexion SSH peut couper avant la réponse.
        pass
