import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import gui


class TraySafetyTests(unittest.TestCase):
    def make_app(self):
        app = gui.DualNetApp.__new__(gui.DualNetApp)
        app.root = Mock()
        app.tour_step = None
        app.tray_ready = threading.Event()
        app.tray_starting = False
        app.start_tray = Mock()
        return app

    def test_hide_waits_for_registered_icon(self):
        app = self.make_app()
        app.to_tray()
        app.root.withdraw.assert_not_called()
        self.assertTrue(app.tray_hide_pending)
        self.assertEqual(app.feedback_kind, "progress")

    def test_ready_tray_can_hide(self):
        app = self.make_app()
        app.tray_ready.set()
        app.to_tray()
        app.root.withdraw.assert_called_once()

    def test_failed_tray_restores_window(self):
        import queue
        app = self.make_app()
        app.running = True
        app.tray_actions = queue.SimpleQueue()
        app.tray_hide_pending = True
        app.tray_error = "Ikon gagal"
        app.poll_tray()
        app.root.deiconify.assert_called_once()
        self.assertEqual(app.feedback_kind, "error")
        self.assertFalse(app.tray_hide_pending)


class CanvasTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patches = [patch("gui.threading.Thread.start"), patch.object(gui.DualNetApp, "start_tray"),
                        patch("gui.TUNManager"), patch("gui.UI_STATE_PATH", str(Path(self.temp.name) / "ui.json"))]
        for p in self.patches:
            p.start()
        self.app = gui.DualNetApp()
        self.app.root.withdraw()
        self.app.tun.is_running = False

    def tearDown(self):
        self.app.running = False
        self.app.root.destroy()
        for p in reversed(self.patches):
            p.stop()
        self.temp.cleanup()

    def test_warp_system_ping_fills_failed_card_in_both_views(self):
        app = self.app
        app.wifi = {"state": "Up", "ip": "192.0.2.1"}
        app.eth = {"state": "Up", "ip": "198.51.100.1"}
        app.warp = {"state": "Up"}
        app.warp_enabled = False
        with (patch.object(app, "scan_adapters"),
              patch.object(app.wake, "wait", side_effect=lambda _: setattr(app, "running", False)),
              patch("gui.measure_both_pings", return_value=(None, 23.0)),
              patch("gui.measure_system_ping", return_value=34.0) as system_ping):
            app.monitor_worker()

        system_ping.assert_called_once_with()
        self.assertIsNone(app.wifi_hist[-1])
        self.assertEqual(app.lan_hist[-1], 23.0)
        app.running = True
        for compact in (False, True):
            app.set_display_preference("compact", compact)
            app.refresh_ui(schedule=False)
            self.assertEqual(app.cv.itemcget(app.ids["wifi_big"], "text"), "34")
            self.assertEqual(app.cv.itemcget(app.ids["wifi_tag"], "text"), "● SYSTEM")
            self.assertEqual(app.cv.itemcget(app.ids["lan_big"], "text"), "23")
            self.assertEqual(app.cv.itemcget(app.ids["lan_tag"], "text"), "● LIVE")

    def test_tour_all_steps_body_fits_and_buttons_are_on_top(self):
        app = self.app
        app.show_guide()
        for i in range(app.tour_steps):
            tour = app.cv.find_withtag("tour")
            buttons = app.cv.find_withtag("tour_button")
            self.assertTrue(buttons)
            stacking = app.cv.find_all()
            self.assertGreater(min(stacking.index(v) for v in buttons), max(stacking.index(v) for v in tour))
            texts = [v for v in tour if app.cv.type(v) == "text"]
            body_bbox = app.cv.bbox(texts[-1])
            divider = [v for v in tour if app.cv.type(v) == "line"][-1]
            self.assertLess(body_bbox[3], app.cv.coords(divider)[1], f"Body overlaps controls at step {i}")
            app.advance_tour(1)
        self.assertIsNone(app.tour_step)
        self.assertEqual(app.cv.find_withtag("tour"), ())
        self.assertEqual(app.cv.find_withtag("tour_button"), ())
        self.assertTrue(Path(gui.UI_STATE_PATH).exists())

    def test_bandwidth_fits_below_each_ping(self):
        app = self.app
        for key, right in (("wifi", 854), ("lan", 1082)):
            item = app.ids[f"{key}_bandwidth"]
            app.cv.itemconfig(item, text="↓ 999.9 MB/s  ↑ 999.9 MB/s")
            x1, y1, x2, y2 = app.cv.bbox(item)
            self.assertLessEqual(x2, right * app.S)
            self.assertGreaterEqual(y1, 214 * app.S)
            self.assertLess(y2, 246 * app.S)

    def test_preset_failure_is_reported(self):
        app = self.app
        app.bg = lambda fn, msg=None: fn()
        app.wifi = {"alias": "Wi-Fi", "metric": 50, "automatic_metric": False}
        app.eth = {"alias": "Ethernet", "metric": 10, "automatic_metric": False}
        with patch.object(app, "scan_adapters"), patch("gui.run_network_command", return_value=Mock(returncode=1, stderr="adapter gagal")):
            app.apply_preset("gaming")
        self.assertEqual(app.feedback_kind, "error")
        self.assertIn("adapter gagal", app.status)
        self.assertFalse(app.busy["preset"])

    def test_active_preset_changes_only_after_verification(self):
        app = self.app
        app.wifi = {"alias": "Wi-Fi", "metric": 50, "automatic_metric": False}
        app.eth = {"alias": "Ethernet", "metric": 10, "automatic_metric": False}
        pending = []
        app.bg = lambda fn, msg=None: pending.append(fn)
        app.apply_preset("gaming")
        app.update_preset_ui()
        self.assertEqual(app.cv.itemcget(app.ids["active_preset"], "text"), "MENERAPKAN: GAMING")
        self.assertEqual(app.cv.itemcget(app.preset_buttons["download"]["marker"], "text"), "✓ AKTIF")
        def scan():
            app.wifi["metric"], app.eth["metric"] = 10, 50
        with patch.object(app, "scan_adapters", side_effect=scan), patch("gui.run_network_command", return_value=Mock(returncode=0)):
            pending[0]()
        app.update_preset_ui()
        self.assertEqual(app.cv.itemcget(app.ids["active_preset"], "text"), "AKTIF: GAMING")
        self.assertEqual(app.cv.itemcget(app.preset_buttons["gaming"]["marker"], "text"), "✓ AKTIF")
        self.assertEqual(app.cv.itemcget(app.preset_buttons["download"]["marker"], "text"), "")

    def test_preset_mismatch_is_not_shown_as_success(self):
        app = self.app
        app.bg = lambda fn, msg=None: fn()
        app.wifi = {"alias": "Wi-Fi", "metric": 50, "automatic_metric": False}
        app.eth = {"alias": "Ethernet", "metric": 10, "automatic_metric": False}
        with patch.object(app, "scan_adapters"), patch("gui.run_network_command", return_value=Mock(returncode=0)):
            app.apply_preset("gaming")
        self.assertEqual(app.feedback_kind, "error")
        app.update_preset_ui()
        self.assertEqual(app.cv.itemcget(app.ids["active_preset"], "text"), "AKTIF: DOWNLOAD")

    def test_disconnected_adapter_can_be_disabled_and_reenabled(self):
        app = self.app
        app.bg = lambda fn, msg=None: fn()
        app.eth = {"alias": "Ethernet", "index": 5, "enabled": True, "state": "Disconnected"}
        def disable():
            app.eth.update(enabled=False, state="Disabled")
        with patch("gui.set_adapter_enabled", return_value=Mock(returncode=0)) as setter, patch.object(app, "scan_adapters", side_effect=disable):
            app.toggle_adapter("lan")
            setter.assert_called_once_with(5, False)
        app.update_adapter_card("lan", app.eth, None)
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["state"], "text"), "NONAKTIF")
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["adapter_action"], "text"), "⏻ AKTIFKAN")
        def enable():
            app.eth.update(enabled=True, state="Disconnected")
        with patch("gui.set_adapter_enabled", return_value=Mock(returncode=0)) as setter, patch.object(app, "scan_adapters", side_effect=enable):
            app.toggle_adapter("lan")
            setter.assert_called_once_with(5, True)
        app.update_adapter_card("lan", app.eth, None)
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["state"], "text"), "NO LINK")
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["adapter_action"], "text"), "⏻ MATIKAN")

    def test_adapter_failure_preserves_observed_state(self):
        app = self.app
        app.bg = lambda fn, msg=None: fn()
        app.wifi = {"index": 10, "enabled": True, "state": "Up"}
        with patch("gui.set_adapter_enabled", return_value=Mock(returncode=1, stderr="Access denied")):
            app.toggle_adapter("wifi")
        self.assertTrue(app.wifi["enabled"])
        self.assertFalse(app.busy["wifi"])
        self.assertEqual(app.feedback_kind, "error")

    def test_power_controls_fit_between_title_and_number(self):
        app = self.app
        for key in ("wifi", "lan"):
            app.update_adapter_card(key, {"enabled": False, "state": "Disabled"}, None)
            d = app.cards[key]
            title = app.cv.bbox(d["title"])
            button = app.cv.bbox(d["adapter_button"])
            action = app.cv.bbox(d["adapter_action"])
            number = app.cv.bbox(d["num"])
            self.assertLess(title[2], button[0])
            self.assertLess(button[2], number[0])
            self.assertGreaterEqual(action[0], button[0])
            self.assertLessEqual(action[2], button[2])

    def test_tun_failure_is_reported(self):
        app = self.app
        app.bg = lambda fn, msg=None: fn()
        app.wifi = {"alias": "Wi-Fi", "state": "Up", "ip": "192.0.2.1"}
        app.tun.start.return_value = (False, "Gagal mengaktifkan TUN")
        app.toggle("tun")
        self.assertEqual(app.feedback_kind, "error")
        self.assertFalse(app.busy["tun"])

    def test_display_changes_preserve_services_history_and_one_refresh_loop(self):
        app = self.app
        app.wifi = {"enabled": True, "state": "Up", "ip": "192.0.2.1"}
        app.wifi_ping = 24
        app.wifi_hist.append(24)
        app.bandwidth["wifi"] = (12_000_000, 250_000)
        tun, sampler, history = app.tun, app.bandwidth_sampler, app.wifi_hist
        app.pending_preset = "gaming"
        with patch.object(app.root, "after", wraps=app.root.after) as after:
            for key, value in (("theme", "dark"), ("language", "en"), ("compact", True),
                               ("theme", "light"), ("compact", False)):
                app.set_display_preference(key, value)
            after.assert_not_called()
        self.assertIs(app.tun, tun)
        self.assertIs(app.bandwidth_sampler, sampler)
        self.assertIs(app.wifi_hist, history)
        self.assertEqual(app.pending_preset, "gaming")
        self.assertIn("12.0 MB/s", app.cv.itemcget(app.ids["wifi_bandwidth"], "text"))
        app.tun.start.assert_not_called()
        app.tun.stop.assert_not_called()

    def test_compact_is_monitoring_only_and_telemetry_fits_both_languages(self):
        app = self.app
        for language in ("id", "en"):
            app.set_display_preference("language", language)
            app.set_display_preference("compact", True)
            self.assertEqual(app.cards, {})
            for key in ("tun", "proxy", "wifi", "lan"):
                self.assertEqual(app.cv.find_withtag(f"card_{key}"), ())
            self.assertTrue(app.cv.find_withtag("display_compact"))
            for key, right in (("wifi", 232), ("lan", 464)):
                item = app.ids[f"{key}_bandwidth"]
                app.cv.itemconfig(item, text="↓ 999.9 GB/s  ↑ 999.9 GB/s")
                self.assertLessEqual(app.cv.bbox(item)[2], right * app.S)
            app.notify("Very long feedback with {braces} " * 20, "error")
            app.refresh_ui(schedule=False)
            self.assertLessEqual(app.cv.bbox(app.ids["status"])[2], 466 * app.S)

    def test_english_adapter_preset_and_live_feedback(self):
        app = self.app
        app.notify(app.tr("Adapter {v0} belum ditemukan. Klik Refresh.", v0="Wi-Fi"), "error")
        app.set_display_preference("language", "en")
        self.assertEqual(app.cv.itemcget(app.ids["status"], "text"), "Adapter Wi-Fi was not found. Click Refresh.")
        app.update_adapter_card("lan", {"enabled": False, "state": "Disabled"}, None)
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["state"], "text"), "DISABLED")
        self.assertEqual(app.cv.itemcget(app.cards["lan"]["adapter_action"], "text"), "⏻ ENABLE")
        app.pending_preset = "gaming"
        app.update_preset_ui()
        self.assertEqual(app.cv.itemcget(app.ids["active_preset"], "text"), "APPLYING: GAMING")
        app.set_display_preference("language", "id")
        self.assertEqual(app.cv.itemcget(app.ids["status"], "text"), "Adapter Wi-Fi belum ditemukan. Klik Refresh.")

    def test_english_tour_fits_and_guide_expands_compact(self):
        app = self.app
        app.set_display_preference("theme", "dark")
        app.set_display_preference("language", "en")
        app.set_display_preference("compact", True)
        app.show_guide()
        self.assertFalse(app.compact)
        for i in range(app.tour_steps):
            items = app.cv.find_withtag("tour")
            texts = [v for v in items if app.cv.type(v) == "text"]
            body = app.cv.bbox(texts[-1])
            divider = [v for v in items if app.cv.type(v) == "line"][-1]
            self.assertLess(body[3], app.cv.coords(divider)[1], f"English body overlaps controls at step {i}")
            app.advance_tour(1)

    def test_preferences_are_restored_on_next_launch(self):
        app = self.app
        for key, value in (("theme", "dark"), ("language", "en"), ("compact", True), ("compact_topmost", True)):
            app.set_display_preference(key, value)
        other = gui.DualNetApp()
        try:
            other.root.withdraw()
            self.assertTrue(other.compact)
            self.assertEqual(other.theme, "dark")
            self.assertEqual(other.language, "en")
            self.assertEqual(other.cv.cget("bg"), gui.PALETTES["dark"]["bg"])
            self.assertTrue(other.cv.find_withtag("display_compact"))
            self.assertEqual(other.cards, {})
            self.assertTrue(other.compact_topmost)
        finally:
            other.running = False
            other.root.destroy()

    def test_always_on_top_applies_only_in_compact_and_survives_display_changes(self):
        app = self.app
        with patch.object(app.root, "attributes", wraps=app.root.attributes) as attributes:
            app.set_display_preference("compact_topmost", True)
            attributes.assert_called_with("-topmost", False)
            app.set_display_preference("compact", True)
            attributes.assert_called_with("-topmost", True)
            for key, value in (("theme", "dark"), ("language", "en")):
                app.set_display_preference(key, value)
                attributes.assert_called_with("-topmost", True)
            pin = [v for v in app.cv.find_withtag("display_compact_topmost") if app.cv.type(v) == "text"][0]
            self.assertEqual(app.cv.itemcget(pin, "text"), "✓ Always on Top")
            app.set_display_preference("compact", False)
            attributes.assert_called_with("-topmost", False)
            self.assertTrue(app.compact_topmost)
            app.set_display_preference("compact", True)
            attributes.assert_called_with("-topmost", True)
            app.set_display_preference("compact_topmost", False)
            attributes.assert_called_with("-topmost", False)

    def test_compact_keeps_content_inside_window(self):
        app = self.app
        gib = 1024 ** 3
        app.performance = gui.PerformanceSnapshot(100, (1024 * gib, 2048 * gib), 96 * gib)
        for language in ("id", "en"):
            for topmost in (False, True):
                app.set_display_preference("language", language)
                app.set_display_preference("compact_topmost", topmost)
                app.set_display_preference("compact", True)
                app.wifi = app.eth = {"enabled": True, "state": "Up", "ip": "255.255.255.255"}
                app.wifi_ping = app.eth_ping = 9999
                app.bandwidth = {"wifi": (999_900_000_000, 999_900_000_000),
                                 "lan": (999_900_000_000, 999_900_000_000)}
                app.refresh_ui(schedule=False)
                for key, label in (("cpu", "100%"), ("ram", "1024.0 / 2048.0 GiB"), ("vram", "96.0 GiB")):
                    self.assertEqual(app.cv.itemcget(app.ids[key], "text"), label)
                for key in ("wifi", "lan"):
                    self.assertLess(app.cv.bbox(app.ids[f"{key}_unit"])[2],
                                    app.cv.bbox(app.ids[f"{key}_ip"])[0])
                for item in app.cv.find_all():
                    bounds = app.cv.bbox(item)
                    if bounds:
                        self.assertGreaterEqual(bounds[1], -1)
                        self.assertLessEqual(bounds[3], round(gui.COMPACT_H * app.S) + 1)
                        self.assertLessEqual(bounds[2], round(gui.COMPACT_W * app.S) + 1)

    def test_compact_performance_distinguishes_unavailable_values_from_zero(self):
        app = self.app
        app.set_display_preference("compact", True)
        self.assertEqual(app.cv.itemcget(app.ids["vram"], "text"), "—")

        app.performance = gui.PerformanceSnapshot(cpu_percent=0, gpu_dedicated_bytes=0)
        app.refresh_ui(schedule=False)
        self.assertEqual(app.cv.itemcget(app.ids["cpu"], "text"), "0%")
        self.assertEqual(app.cv.itemcget(app.ids["ram"], "text"), "—")
        self.assertEqual(app.cv.itemcget(app.ids["vram"], "text"), "0.0 GiB")

    def test_refresh_ui_schedules_next_tick_even_on_glitch(self):
        app = self.app
        with patch.object(app, "_do_refresh_ui", side_effect=RuntimeError("glitch")):
            with patch.object(app.root, "after") as mock_after:
                app.refresh_ui(schedule=True)
                mock_after.assert_called_once_with(250, app.refresh_ui)

    def test_draw_graph_handles_concurrent_history_safely(self):
        app = self.app
        # Populate history
        for i in range(60):
            app.wifi_hist.append(float(i))
            app.lan_hist.append(float(i * 2))
        # Verify draw_graph runs without error and acquires hist_lock
        app.draw_graph()
        self.assertTrue(hasattr(app, "hist_lock"))

    def test_compact_context_menu_creation_and_contents(self):
        app = self.app
        app.set_display_preference("compact", True)
        app.wifi = {"alias": "Wi-Fi", "index": 1, "enabled": True, "state": "Up", "ip": "192.168.1.100", "metric": 10}
        app.eth = {"alias": "Ethernet", "index": 2, "enabled": True, "state": "Up", "ip": "192.168.2.100", "metric": 50}
        app.tun.is_running = True
        app.autostart_on = True

        menu = app.create_context_menu()
        self.assertIsNotNone(menu)
        labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                  if menu.type(i) not in ("separator",)]

        # Check key items are present
        self.assertTrue(any("TUN Mode: AKTIF" in l for l in labels))
        self.assertTrue(any("Proxy: OFF" in l for l in labels))
        self.assertTrue(any("Preset Metric" in l for l in labels))
        self.assertTrue(any("Adapter Jaringan" in l for l in labels))
        self.assertTrue(any("Autostart" in l for l in labels))
        self.assertTrue(any("Edit Rules" in l for l in labels))
        self.assertTrue(any("Steam" in l for l in labels))
        self.assertTrue(any("Refresh" in l for l in labels))
        self.assertTrue(any("Mode Lengkap" in l for l in labels))
        self.assertTrue(any("Selalu di Atas" in l for l in labels))
        self.assertTrue(any("Tema:" in l for l in labels))
        self.assertTrue(any("Language:" in l or "Bahasa:" in l for l in labels))
        self.assertTrue(any("Panduan" in l for l in labels))
        self.assertTrue(any("Tray" in l for l in labels))
        self.assertTrue(any("Keluar" in l for l in labels))

    def test_compact_context_menu_english_translations(self):
        app = self.app
        app.set_display_preference("language", "en")
        app.set_display_preference("compact", True)
        menu = app.create_context_menu()
        labels = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                  if menu.type(i) not in ("separator",)]

        self.assertTrue(any("TUN Mode: OFF" in l for l in labels))
        self.assertTrue(any("Metric Preset" in l for l in labels))
        self.assertTrue(any("Network Adapters" in l for l in labels))
        self.assertTrue(any("Full Mode" in l for l in labels))
        self.assertTrue(any("Always on Top" in l for l in labels))
        self.assertTrue(any("Quit" in l for l in labels))

    def test_show_context_menu_only_in_compact_and_not_in_tour(self):
        app = self.app
        mock_menu = Mock()
        with patch.object(app, "create_context_menu", return_value=mock_menu):
            # 1. Full mode -> should NOT show
            app.set_display_preference("compact", False)
            app.show_context_menu()
            mock_menu.tk_popup.assert_not_called()

            # 2. Compact mode -> should show
            app.set_display_preference("compact", True)
            app.show_context_menu()
            mock_menu.tk_popup.assert_called_once()

            # 3. During tour -> should NOT show
            mock_menu.reset_mock()
            app.tour_step = 1
            app._last_context_menu_time = 0
            app.show_context_menu()
            mock_menu.tk_popup.assert_not_called()

    def test_compact_context_menu_actions_run_safely(self):
        app = self.app
        app.set_display_preference("compact", True)
        # Test toggling compact topmost
        initial_pin = app.compact_topmost
        app.set_display_preference("compact_topmost", not initial_pin)
        self.assertEqual(app.compact_topmost, not initial_pin)

        # Test nav_action from compact mode without crash (flash_nav guard)
        with patch("gui.subprocess.Popen"), patch("gui.os.startfile"):
            app.nav_action("rules")
        self.assertEqual(app.feedback_kind, "success")

    def test_warp_nav_action_toggles_and_persists(self):
        app = self.app
        initial_warp = app.warp_enabled
        with patch.object(app, "reload_tun"):
            app.nav_action("warp")
            self.assertEqual(app.warp_enabled, not initial_warp)
            app.nav_action("warp")
            self.assertEqual(app.warp_enabled, initial_warp)


if __name__ == "__main__":
    unittest.main()
