"""
Zero-Configuration Smart Transparent Virtual Adapter (TUN Mode) Manager.
Utilizes Sing-box core and Wintun driver to route traffic seamlessly per-process.
"""

import os
import sys
import re
import json
import time
import ctypes
import io
import urllib.request
import zipfile
import subprocess
import hashlib
import platform
import struct
from typing import Optional, Dict, Any, Tuple, List

from engine.winutil import APP_DIR

BIN_DIR = os.path.join(APP_DIR, "engine", "bin")
SING_BOX_EXE = os.path.join(BIN_DIR, "sing-box.exe")
WINTUN_DLL = os.path.join(BIN_DIR, "wintun.dll")
CONFIG_PATH = os.path.join(BIN_DIR, "tun_config.json")
LOG_PATH = os.path.join(BIN_DIR, "sing-box.log")
RULES_PATH = os.path.join(APP_DIR, "routing_rules.json")
CLASH_API_ADDR = "127.0.0.1:19090"
MAX_LOG_BYTES = 5 * 1024 * 1024  # 5 MB safety cap

DEFAULT_RULES = {
    "description": "DualNet Smart Process Routing Rules (TUN Virtual Adapter)",
    "download_processes": [
        "idman.exe",
        "steam.exe",
        "steamservice.exe",
        "steamwebhelper.exe",
        "qbittorrent.exe",
        "utorrent.exe",
        "BitTorrent.exe",
        "Transmission.exe",
        "EpicGamesLauncher.exe",
        "Battle.net.exe",
        "Agent.exe",
        "Origin.exe",
        "EADesktop.exe",
        "EABackgroundService.exe",
        "GOG Galaxy.exe",
        "GalaxyClient.exe",
        "RiotClientServices.exe",
        "XboxApp.exe",
        "GamingServices.exe",
        "aria2c.exe",
        "wget.exe",
        "parsec.exe",
        "parsecd.exe",
        "pservice.exe",
        "curl.exe"
    ],
    "wifi_processes": [
        "remoting_host.exe",
        "remoting_network.exe",
        "remoting_desktop.exe"
    ],
    "gaming_processes": [
        "cs2.exe",
        "valorant.exe",
        "vgc.exe",
        "VALORANT-Win64-Shipping.exe",
        "dota2.exe",
        "league of legends.exe",
        "leagueclient.exe",
        "leagueclientux.exe",
        "r5apex.exe",
        "GenshinImpact.exe",
        "StarRail.exe",
        "ZenlessZoneZero.exe",
        "Overwatch.exe",
        "FortniteClient-Win64-Shipping.exe",
        "RobloxPlayerBeta.exe",
        "GTA5.exe",
        "GTA5_BE.exe",
        "GTA5_Enhanced.exe",
        "GTA5_Enhanced_BE.exe",
        "Discord.exe",
        "ts3client_win64.exe"
    ],
    "download_domains": [],
    "wifi_domains": [],
    "default_outbound": "wifi"
}

def is_admin() -> bool:
    """Checks whether the script is currently running with Administrator privileges."""
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except Exception:
        return False

SING_BOX_VERSION = "1.14.4"
SING_BOX_SHA256 = {
    "amd64": "99185d75d314a07dbba4a130c8ad986cbeb629a07927975636b341ca61f991df",
    "arm64": "8cd0a4d0cd8cd480be5731ac31f17038969a42d12add9feb6e031fd43d85bbae",
    "386": "7994c40c5c1316777bdd29216a5dd7f134f894fad0afaa1efe7b872e60ed1dd9",
}
WINTUN_SHA256 = "07c256185d6ee3652e09fa55c0b673e2624b565e02c4b9091c79ca7d2f24ef51"


def binary_architecture() -> str:
    """Match the Python process architecture, including Windows emulation."""
    if struct.calcsize("P") == 4:
        return "386"
    machine = os.environ.get("PROCESSOR_ARCHITECTURE", platform.machine()).lower()
    if machine in ("arm64", "aarch64"):
        return "arm64"
    if machine in ("amd64", "x86_64"):
        return "amd64"
    raise RuntimeError(f"Unsupported processor architecture: {machine}")


def _install_archive(url, digest, member_suffix, destination):
    """Verify the official ZIP before atomically installing one exact member."""
    req = urllib.request.Request(url, headers={"User-Agent": "DualNet-Splitter"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        content = resp.read()
    if hashlib.sha256(content).hexdigest() != digest:
        raise ValueError("Download checksum mismatch; installation cancelled.")
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        names = [name for name in archive.namelist() if name.endswith(member_suffix)]
        if len(names) != 1:
            raise ValueError("Expected runtime binary was not found in the official archive.")
        temporary = destination + ".tmp"
        try:
            with open(temporary, "wb") as stream:
                stream.write(archive.read(names[0]))
            os.replace(temporary, destination)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def ensure_binaries(progress_callback=None) -> bool:
    """Ensures sing-box.exe and wintun.dll exist in engine/bin. Downloads them if absent."""
    os.makedirs(BIN_DIR, exist_ok=True)
    if os.path.exists(SING_BOX_EXE) and os.path.exists(WINTUN_DLL):
        return True

    try:
        arch = binary_architecture()
        if not os.path.exists(SING_BOX_EXE):
            if progress_callback:
                progress_callback("Mengunduh Sing-box Core resmi (v1.14.4)...")
            url = f"https://github.com/SagerNet/sing-box/releases/download/v{SING_BOX_VERSION}/sing-box-{SING_BOX_VERSION}-windows-{arch}.zip"
            _install_archive(url, SING_BOX_SHA256[arch], "/sing-box.exe", SING_BOX_EXE)

        if not os.path.exists(WINTUN_DLL):
            if progress_callback:
                progress_callback("Mengunduh driver Wintun resmi (WireGuard)...")
            url = "https://www.wintun.net/builds/wintun-0.14.1.zip"
            wintun_arch = "x86" if arch == "386" else arch
            _install_archive(url, WINTUN_SHA256, f"/{wintun_arch}/wintun.dll", WINTUN_DLL)

        return os.path.exists(SING_BOX_EXE) and os.path.exists(WINTUN_DLL)
    except Exception as e:
        if progress_callback:
            progress_callback(f"Gagal mengunduh binary: {e}")
        return False

def load_rules() -> Dict[str, Any]:
    """Loads routing rules from routing_rules.json or creates default if missing."""
    if not os.path.exists(RULES_PATH):
        try:
            with open(RULES_PATH, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_RULES, f, indent=4)
        except Exception:
            return DEFAULT_RULES
        return DEFAULT_RULES

    try:
        with open(RULES_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return DEFAULT_RULES

def save_rules(rules: Dict[str, Any]):
    """Saves routing rules to routing_rules.json."""
    try:
        with open(RULES_PATH, "w", encoding="utf-8") as f:
            json.dump(rules, f, indent=4)
    except Exception:
        pass

class TUNManager:
    def __init__(self):
        self.process: Optional[subprocess.Popen] = None
        self.is_running = False
        self.rules = load_rules()
        self.last_error = ""
        self.active_signature: Optional[Tuple[Any, ...]] = None
        self._prev_conn_bytes: Dict[str, int] = {}
        self._prev_conn_time: float = 0.0

    def reload_rules(self):
        self.rules = load_rules()

    @staticmethod
    def _clean_list(items: Any) -> List[str]:
        if not isinstance(items, list):
            return []
        return [str(x).strip() for x in items if str(x).strip()]

    def generate_config(
        self,
        wifi_alias: str,
        eth_alias: Optional[str],
        warp_enabled: bool = False,
        warp_alias: Optional[str] = None,
        default_outbound_override: Optional[str] = None,
        debug_log: bool = False,
    ) -> Dict[str, Any]:
        """Generates sing-box JSON configuration for transparent TUN process & domain routing."""
        self.reload_rules()
        down_procs = self._clean_list(self.rules.get("download_processes", []))
        game_procs = self._clean_list(self.rules.get("gaming_processes", []))
        wifi_procs = self._clean_list(self.rules.get("wifi_processes", []))
        down_domains = self._clean_list(self.rules.get("download_domains", []))
        wifi_domains = self._clean_list(self.rules.get("wifi_domains", []))

        # Inbound TUN configuration (exclude local/private LAN subnets from TUN route)
        inbounds = [
            {
                "type": "tun",
                "tag": "tun-in",
                "interface_name": "DualNetTUN",
                "address": ["172.19.0.1/30"],
                "auto_route": True,
                "strict_route": False,
                "route_exclude_address": [
                    "10.0.0.0/8",
                    "192.168.0.0/16",
                    "169.254.0.0/16",
                    "fc00::/7"
                ],
                "stack": "mixed"
            }
        ]

        # Primary outbound interface:
        # If WARP is enabled and active, bind to Cloudflare WARP adapter; otherwise fallback to Wi-Fi.
        primary_outbound_if = warp_alias if (warp_enabled and warp_alias) else wifi_alias

        # Outbounds
        outbounds = [
            {
                "type": "direct",
                "tag": "wifi_out",
                "bind_interface": primary_outbound_if
            }
        ]

        wifi_process_outbound = "wifi_out"
        if wifi_procs and primary_outbound_if != wifi_alias:
            wifi_process_outbound = "wifi_direct_out"
            outbounds.append({
                "type": "direct",
                "tag": wifi_process_outbound,
                "bind_interface": wifi_alias
            })

        if eth_alias:
            outbounds.append({
                "type": "direct",
                "tag": "lan_out",
                "bind_interface": eth_alias
            })

        # Determine final/default outbound from override or routing_rules.json
        desired_default = (default_outbound_override or self.rules.get("default_outbound") or "wifi").strip().lower()
        final_outbound = "lan_out" if (desired_default in ("lan", "ethernet", "lan_out") and eth_alias) else "wifi_out"

        # Routing rules: sniff first -> hijack DNS -> process & domain rules
        route_rules: List[Dict[str, Any]] = [
            {
                "action": "sniff"
            },
            {
                "protocol": "dns",
                "action": "hijack-dns"
            }
        ]

        if wifi_procs:
            route_rules.append({
                "action": "route",
                "process_name": wifi_procs,
                "outbound": wifi_process_outbound
            })

        # If Ethernet is available, route download processes & domains to LAN
        if eth_alias and down_procs:
            route_rules.append({
                "action": "route",
                "process_name": down_procs,
                "outbound": "lan_out"
            })

        if eth_alias and down_domains:
            route_rules.append({
                "action": "route",
                "domain_suffix": down_domains,
                "outbound": "lan_out"
            })

        if game_procs:
            route_rules.append({
                "action": "route",
                "process_name": game_procs,
                "outbound": "wifi_out"
            })

        if wifi_domains:
            route_rules.append({
                "action": "route",
                "domain_suffix": wifi_domains,
                "outbound": "wifi_out"
            })

        cfg = {
            "log": {
                "level": "info" if debug_log else "warn",
                "timestamp": True
            },
            "dns": {
                "servers": [
                    {
                        "tag": "dns-direct",
                        "type": "udp",
                        "server": "1.1.1.1",
                        "detour": "wifi_out"
                    }
                ]
            },
            "inbounds": inbounds,
            "outbounds": outbounds,
            "route": {
                "rules": route_rules,
                "final": final_outbound,
                "auto_detect_interface": True
            },
            "experimental": {
                "clash_api": {
                    "external_controller": CLASH_API_ADDR
                }
            }
        }
        return cfg

    def get_active_connections(self, timeout: float = 1.0) -> List[Dict[str, Any]]:
        """Fetches live per-process connections from sing-box Clash API (localhost only)."""
        if not self.is_running:
            return []
        try:
            req = urllib.request.Request(f"http://{CLASH_API_ADDR}/connections")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            conns = data.get("connections") or []
            result = []
            for c in conns:
                meta = c.get("metadata") or {}
                proc = meta.get("processPath") or meta.get("process") or ""
                proc_name = os.path.basename(proc) if proc else "unknown"
                host = meta.get("host") or meta.get("destinationIP") or ""
                port = meta.get("destinationPort") or ""
                chains = c.get("chains") or []
                outbound = chains[0] if chains else "direct"
                result.append({
                    "id": str(c.get("id") or ""),
                    "process": proc_name,
                    "host": f"{host}:{port}" if port else host,
                    "network": (meta.get("network") or "").upper(),
                    "outbound": outbound,
                    "download": int(c.get("download") or 0),
                    "upload": int(c.get("upload") or 0),
                })
            return result
        except Exception:
            return []

    def sample_top_apps(self, timeout: float = 0.6) -> Dict[str, Optional[Tuple[str, float]]]:
        """Returns {'wifi': (exe, bytes_per_sec) | None, 'lan': (exe, bytes_per_sec) | None}."""
        empty: Dict[str, Optional[Tuple[str, float]]] = {"wifi": None, "lan": None}
        if not self.is_running:
            self._prev_conn_bytes.clear()
            self._prev_conn_time = 0.0
            return empty

        conns = self.get_active_connections(timeout=timeout)
        now = time.monotonic()
        prev_time = self._prev_conn_time
        elapsed = (now - prev_time) if prev_time > 0 else 0.0
        current_totals: Dict[str, int] = {}
        rates: Dict[str, Dict[str, float]] = {"wifi": {}, "lan": {}}

        for c in conns:
            cid = c.get("id") or f"{c['process']}|{c['host']}|{c['outbound']}"
            total = c["download"] + c["upload"]
            current_totals[cid] = total

            outbound = c["outbound"]
            if outbound == "lan_out":
                bucket = "lan"
            elif outbound in ("wifi_out", "wifi_direct_out"):
                bucket = "wifi"
            else:
                continue

            if elapsed > 0.05:
                prev_val = self._prev_conn_bytes.get(cid)
                delta = (total - prev_val) if prev_val is not None else total
                if delta > 0:
                    proc = c["process"] or "unknown"
                    rates[bucket][proc] = rates[bucket].get(proc, 0.0) + (delta / elapsed)

        self._prev_conn_bytes = current_totals
        self._prev_conn_time = now

        top: Dict[str, Optional[Tuple[str, float]]] = {"wifi": None, "lan": None}
        for bucket in ("wifi", "lan"):
            if rates[bucket]:
                best_proc, best_rate = max(rates[bucket].items(), key=lambda kv: kv[1])
                if best_rate >= 100.0:
                    top[bucket] = (best_proc, best_rate)
        return top

    def start(
        self,
        wifi_alias: str,
        eth_alias: Optional[str],
        warp_enabled: bool = False,
        warp_alias: Optional[str] = None,
        default_outbound_override: Optional[str] = None,
        debug_log: bool = False,
    ) -> Tuple[bool, str]:
        """Starts the TUN Virtual Adapter."""
        if self.is_running and self.process and self.process.poll() is None:
            return True, "Virtual Adapter (TUN) sudah berjalan."

        if not is_admin():
            return False, "Diperlukan izin Administrator (Run as Administrator) untuk mengaktifkan Virtual Adapter!"

        if not ensure_binaries():
            return False, "File sing-box.exe atau wintun.dll belum tersedia di engine/bin/."

        cfg = self.generate_config(
            wifi_alias,
            eth_alias,
            warp_enabled=warp_enabled,
            warp_alias=warp_alias,
            default_outbound_override=default_outbound_override,
            debug_log=debug_log,
        )
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
        except Exception as e:
            return False, f"Gagal membuat file config TUN: {e}"

        # Test config validity first
        check_res = subprocess.run(
            [SING_BOX_EXE, "check", "-c", CONFIG_PATH],
            capture_output=True,
            text=True,
            cwd=BIN_DIR
        )
        if check_res.returncode != 0:
            err = check_res.stderr.strip() or check_res.stdout.strip()
            self.last_error = err
            return False, f"Validasi config TUN gagal: {err}"

        # Spawn sing-box in background (always truncate log on start to prevent unbounded growth)
        try:
            log_file = open(LOG_PATH, "w", encoding="utf-8")
            creation_flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
            self.process = subprocess.Popen(
                [SING_BOX_EXE, "run", "-c", CONFIG_PATH],
                stdout=log_file,
                stderr=subprocess.STDOUT,
                cwd=BIN_DIR,
                creationflags=creation_flags
            )

            # The child holds its own handle; close the parent's duplicate.
            log_file.close()
            # Wait briefly to ensure it initializes properly
            time.sleep(1.5)
            if self.process.poll() is not None:
                with open(LOG_PATH, "r", encoding="utf-8", errors="ignore") as f:
                    log_content = re.sub(r"\x1b\[[0-9;]*m", "", f.read()).strip()
                self.is_running = False
                self.active_signature = None
                self.last_error = log_content
                return False, f"Virtual Adapter gagal start: {log_content[-200:] if len(log_content) > 200 else log_content}"

            self.is_running = True
            self.active_signature = (
                wifi_alias,
                eth_alias,
                bool(warp_enabled),
                warp_alias if warp_enabled else None,
                default_outbound_override,
            )
            return True, "Virtual Adapter (TUN) BERHASIL aktif! Mode Zero-Config berjalan."
        except Exception as e:
            self.is_running = False
            self.active_signature = None
            self.last_error = str(e)
            return False, f"Error saat memulai TUN: {e}"

    def stop(self) -> Tuple[bool, str]:
        """Stops the TUN Virtual Adapter cleanly without touching unrelated processes."""
        self.is_running = False
        self.active_signature = None
        if self.process:
            try:
                self.process.terminate()
                self.process.wait(timeout=3)
            except Exception:
                try:
                    self.process.kill()
                except Exception:
                    pass
            self.process = None

        return True, "Virtual Adapter (TUN) telah dinonaktifkan."

    def restart(
        self,
        wifi_alias: str,
        eth_alias: Optional[str],
        warp_enabled: bool = False,
        warp_alias: Optional[str] = None,
        default_outbound_override: Optional[str] = None,
        debug_log: bool = False,
    ) -> Tuple[bool, str]:
        """Restarts the TUN Virtual Adapter cleanly with new settings."""
        self.stop()
        return self.start(
            wifi_alias,
            eth_alias,
            warp_enabled=warp_enabled,
            warp_alias=warp_alias,
            default_outbound_override=default_outbound_override,
            debug_log=debug_log,
        )

    def check_health(self) -> bool:
        """Verifies if the TUN background process is still active."""
        if self.process:
            if self.process.poll() is not None:
                self.is_running = False
                return False
            self.is_running = True
            return True
        self.is_running = False
        return False
