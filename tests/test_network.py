import json
import unittest
from unittest.mock import Mock, call, patch

from engine.network import (adapter_enabled, detect_metric_preset, get_network_interfaces,
                            measure_system_ping, run_network_command, set_adapter_enabled)


class NetworkControlTests(unittest.TestCase):
    @patch("engine.network.icmp_ping", side_effect=[None, 34.0])
    def test_system_ping_tries_secondary_target_without_binding_source(self, icmp_ping):
        self.assertEqual(measure_system_ping(), 34.0)
        self.assertEqual(icmp_ping.call_args_list, [call(None, "1.1.1.1", 800), call(None, "8.8.8.8", 800)])

    def test_adapter_admin_state_is_separate_from_link_state(self):
        self.assertTrue(adapter_enabled({"state": "Disconnected", "enabled": True}))
        self.assertFalse(adapter_enabled({"state": "Disabled", "enabled": False}))
        self.assertFalse(adapter_enabled(None))

    def test_presets_require_matching_automatic_and_metric_settings(self):
        wifi = {"metric": 10, "automatic_metric": False}
        lan = {"metric": 50, "automatic_metric": False}
        self.assertEqual(detect_metric_preset(wifi, lan), "gaming")
        self.assertEqual(detect_metric_preset(lan, wifi), "download")
        self.assertEqual(detect_metric_preset(dict(wifi, automatic_metric=True), dict(lan, automatic_metric=True)), "reset")
        self.assertEqual(detect_metric_preset(dict(wifi, automatic_metric=True), lan), "custom")
        self.assertEqual(detect_metric_preset(dict(wifi, metric=20), lan), "custom")
        self.assertEqual(detect_metric_preset(wifi, None), "unknown")
        self.assertEqual(detect_metric_preset({"metric": 10}, lan), "unknown")

    def test_power_change_targets_one_index(self):
        with patch("engine.network.run_network_command", return_value=Mock(returncode=0)) as runner:
            set_adapter_enabled(10, False)
            command = runner.call_args.args[0]
            self.assertIn("$_.ifIndex -eq 10", command)
            self.assertIn("$adapter | Disable-NetAdapter -Confirm:$false -EA Stop", command)
            set_adapter_enabled(5, True)
            self.assertIn("Enable-NetAdapter", runner.call_args.args[0])

    def test_elevation_keeps_exit_code_and_hidden_window(self):
        with patch("engine.network.ctypes.windll.shell32.IsUserAnAdmin", return_value=0), patch("engine.network.subprocess.run") as runner:
            run_network_command("Write-Output 'ok'")
            command = runner.call_args.args[0][-1]
            self.assertIn("-WindowStyle Hidden", command)
            self.assertIn("exit $p.ExitCode", command)

    def test_parser_keeps_disabled_adapters_and_automatic_metric(self):
        data = [{"InterfaceAlias": "Wi-Fi", "InterfaceIndex": 10, "InterfaceMetric": 10,
                 "AutomaticMetric": "Disabled", "ConnectionState": "Up", "Enabled": True},
                {"InterfaceAlias": "Ethernet", "InterfaceIndex": 5, "InterfaceMetric": 50,
                 "AutomaticMetric": "Enabled", "ConnectionState": "Disabled", "Enabled": False}]
        with patch("engine.network.run_powershell", return_value=json.dumps(data)):
            adapters = get_network_interfaces()
        self.assertFalse(adapters["Wi-Fi"]["automatic_metric"])
        self.assertTrue(adapters["Ethernet"]["automatic_metric"])
        self.assertFalse(adapters["Ethernet"]["enabled"])

    def test_transient_scan_failure_preserves_known_adapters(self):
        from engine.network import find_primary_adapters
        data = [{"InterfaceAlias": "Wi-Fi", "InterfaceIndex": 10, "InterfaceType": 71, "HardwareInterface": True,
                 "InterfaceMetric": 10, "AutomaticMetric": "Disabled", "ConnectionState": "Up", "Enabled": True, "IPAddress": "192.168.1.5"},
                {"InterfaceAlias": "Ethernet", "InterfaceIndex": 5, "InterfaceType": 6, "HardwareInterface": True,
                 "InterfaceMetric": 50, "AutomaticMetric": "Disabled", "ConnectionState": "Up", "Enabled": True, "IPAddress": "192.168.2.10"}]
        with patch("engine.network.run_powershell", return_value=json.dumps(data)):
            wifi, eth = find_primary_adapters()
        self.assertIsNotNone(wifi)
        self.assertIsNotNone(eth)
        # Simulate transient PowerShell timeout returning empty
        with patch("engine.network.run_powershell", return_value=""):
            wifi2, eth2 = find_primary_adapters()
        self.assertIsNotNone(wifi2)
        self.assertIsNotNone(eth2)
        self.assertEqual(wifi2["alias"], "Wi-Fi")
        self.assertEqual(eth2["alias"], "Ethernet")

    def test_warp_adapter_detection_and_exclusion(self):
        from engine.network import find_primary_adapters, find_warp_adapter
        data = [
            {"InterfaceAlias": "Wi-Fi", "InterfaceIndex": 10, "InterfaceType": 71, "HardwareInterface": True,
             "InterfaceMetric": 10, "AutomaticMetric": "Disabled", "ConnectionState": "Up", "Enabled": True, "IPAddress": "192.168.1.5"},
            {"InterfaceAlias": "Ethernet", "InterfaceIndex": 5, "InterfaceType": 6, "HardwareInterface": True,
             "InterfaceMetric": 50, "AutomaticMetric": "Disabled", "ConnectionState": "Up", "Enabled": True, "IPAddress": "192.168.2.10"},
            {"InterfaceAlias": "CloudflareWARP", "InterfaceDescription": "Cloudflare WARP Adapter", "InterfaceIndex": 30,
             "InterfaceType": 6, "HardwareInterface": False, "InterfaceMetric": 5, "AutomaticMetric": "Disabled",
             "ConnectionState": "Up", "Enabled": True, "IPAddress": "172.16.0.2"}
        ]
        with patch("engine.network.run_powershell", return_value=json.dumps(data)):
            wifi, eth = find_primary_adapters()
            warp = find_warp_adapter()

        self.assertIsNotNone(wifi)
        self.assertEqual(wifi["alias"], "Wi-Fi")
        self.assertIsNotNone(eth)
        self.assertEqual(eth["alias"], "Ethernet")
        self.assertNotEqual(eth["alias"], "CloudflareWARP")
        self.assertIsNotNone(warp)
        self.assertEqual(warp["alias"], "CloudflareWARP")

    def test_warp_adapter_none_when_disconnected(self):
        from engine.network import find_warp_adapter
        data = [
            {"InterfaceAlias": "CloudflareWARP", "InterfaceDescription": "Cloudflare WARP Adapter", "InterfaceIndex": 30,
             "InterfaceType": 6, "HardwareInterface": False, "InterfaceMetric": 5, "AutomaticMetric": "Disabled",
             "ConnectionState": "Disconnected", "Enabled": True, "IPAddress": ""}
        ]
        with patch("engine.network.run_powershell", return_value=json.dumps(data)):
            warp = find_warp_adapter()
        self.assertIsNone(warp)


if __name__ == "__main__":
    unittest.main()
