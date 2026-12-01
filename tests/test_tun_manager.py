import unittest
import os
import json
import subprocess
import tempfile
from unittest.mock import Mock, mock_open, patch

from engine.tun_manager import BIN_DIR, CONFIG_PATH, SING_BOX_EXE, TUNManager


class TUNManagerWarpTests(unittest.TestCase):
    def setUp(self):
        self.tun = TUNManager()

    def test_config_without_warp(self):
        cfg = self.tun.generate_config(wifi_alias="Wi-Fi", eth_alias="Ethernet", warp_enabled=False)
        wifi_out = next(o for o in cfg["outbounds"] if o["tag"] == "wifi_out")
        lan_out = next(o for o in cfg["outbounds"] if o["tag"] == "lan_out")
        self.assertEqual(wifi_out["bind_interface"], "Wi-Fi")
        self.assertEqual(lan_out["bind_interface"], "Ethernet")

    def test_config_with_warp_enabled_and_connected(self):
        cfg = self.tun.generate_config(
            wifi_alias="Wi-Fi",
            eth_alias="Ethernet",
            warp_enabled=True,
            warp_alias="CloudflareWARP"
        )
        wifi_out = next(o for o in cfg["outbounds"] if o["tag"] == "wifi_out")
        lan_out = next(o for o in cfg["outbounds"] if o["tag"] == "lan_out")
        # Primary outbound is bound to CloudflareWARP tunnel
        self.assertEqual(wifi_out["bind_interface"], "CloudflareWARP")
        # Download outbound stays bound to physical Ethernet
        self.assertEqual(lan_out["bind_interface"], "Ethernet")

    def test_config_with_warp_fallback_when_offline(self):
        cfg = self.tun.generate_config(
            wifi_alias="Wi-Fi",
            eth_alias="Ethernet",
            warp_enabled=True,
            warp_alias=None
        )
        wifi_out = next(o for o in cfg["outbounds"] if o["tag"] == "wifi_out")
        # Fallback binds to physical Wi-Fi
        self.assertEqual(wifi_out["bind_interface"], "Wi-Fi")

    def test_remote_desktop_routes_use_physical_adapters_with_warp_active(self):
        cfg = self.tun.generate_config(
            wifi_alias="Wi-Fi",
            eth_alias="Ethernet",
            warp_enabled=True,
            warp_alias="CloudflareWARP",
        )
        interfaces = {outbound["tag"]: outbound["bind_interface"] for outbound in cfg["outbounds"]}
        cases = {
            "Wi-Fi": ("remoting_host.exe", "remoting_network.exe", "remoting_desktop.exe"),
            "Ethernet": ("parsec.exe", "parsecd.exe", "pservice.exe"),
        }
        for interface, processes in cases.items():
            for process in processes:
                with self.subTest(process=process):
                    rule = next(
                        rule for rule in cfg["route"]["rules"]
                        if process in rule.get("process_name", [])
                    )
                    self.assertEqual(interfaces[rule["outbound"]], interface)

    def test_generated_warp_config_passes_singbox_check(self):
        if not os.path.exists(SING_BOX_EXE):
            self.skipTest("sing-box.exe not found in engine/bin")
        cfg = self.tun.generate_config(
            wifi_alias="Wi-Fi",
            eth_alias="Ethernet",
            warp_enabled=True,
            warp_alias="CloudflareWARP"
        )
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_config = os.path.join(tmp_dir, "warp_config.json")
            with open(tmp_config, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            res = subprocess.run(
                [SING_BOX_EXE, "check", "-c", tmp_config],
                capture_output=True,
                text=True,
                cwd=BIN_DIR
            )
            self.assertEqual(res.returncode, 0, f"sing-box check failed: {res.stderr or res.stdout}")

    def test_config_log_warn_private_exclude_clash_api_and_default_outbound(self):
        cfg = self.tun.generate_config(
            wifi_alias="Wi-Fi",
            eth_alias="Ethernet",
            default_outbound_override="lan",
        )
        self.assertEqual(cfg["log"]["level"], "warn")
        self.assertEqual(cfg["route"]["final"], "lan_out")
        self.assertIn("192.168.0.0/16", cfg["inbounds"][0]["route_exclude_address"])
        self.assertIn("clash_api", cfg["experimental"])
        self.assertTrue(any(r.get("action") == "hijack-dns" for r in cfg["route"]["rules"]))

    def test_start_and_stop_manage_only_the_owned_process(self):
        with (
            patch("engine.winutil.process_exists", return_value=True),
            patch("engine.tun_manager.is_admin", return_value=True),
            patch("engine.tun_manager.ensure_binaries", return_value=True),
            patch("engine.tun_manager.open", mock_open()),
            patch("engine.tun_manager.time.sleep"),
            patch("engine.tun_manager.subprocess.run", return_value=Mock(returncode=0)) as run,
            patch("engine.tun_manager.subprocess.Popen") as popen,
        ):
            tun = TUNManager()
            child = popen.return_value
            child.poll.return_value = None

            self.assertFalse(tun.check_health())
            self.assertTrue(tun.start("Wi-Fi", "Ethernet")[0])
            self.assertTrue(tun.check_health())
            self.assertTrue(tun.stop()[0])
            self.assertFalse(tun.check_health())

        run.assert_called_once_with(
            [SING_BOX_EXE, "check", "-c", CONFIG_PATH], capture_output=True, text=True, cwd=BIN_DIR
        )
        self.assertEqual(popen.call_args.args[0], [SING_BOX_EXE, "run", "-c", CONFIG_PATH])
        child.terminate.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
