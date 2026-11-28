import importlib.util
import os
import threading
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from bus_data import Arrival, PollingWorker, StopState, StopUpdate, parse_services
from fake_canvas import RecordingCanvas


class Widget:
    """Small widget/scheduler double; no native display or API is used."""

    def __init__(self, parent=None, **options):
        self.options = options
        self.children = []
        self.callbacks = []
        self.destroyed = False
        if parent is not None:
            parent.children.append(self)

    def pack(self, **kwargs): pass
    def bind(self, *args): pass
    def grid(self, **kwargs): pass
    def grid_columnconfigure(self, *args, **kwargs): pass
    def configure(self, **kwargs): self.options.update(kwargs)
    config = configure
    def title(self, value): pass
    def geometry(self, value): pass
    def protocol(self, *args): pass
    def mainloop(self): pass
    def winfo_children(self): return list(self.children)
    def cget(self, name): return self.options.get(name)
    def after(self, delay, callback): self.callbacks.append((delay, callback))
    def destroy(self): self.destroyed = True


class WorkerDouble:
    def __init__(self):
        self.updates = []
        self.fail = False
        self.stopped = False

    def start(self): pass
    def stop(self): self.stopped = True
    def drain(self):
        if self.fail:
            raise RuntimeError("injected queue consumer failure")
        updates, self.updates = self.updates, []
        return updates


class Canvas(Widget, RecordingCanvas):
    def __init__(self, parent=None, **options):
        Widget.__init__(self, parent, **options)
        RecordingCanvas.__init__(self)


class EmptyResponse:
    status_code = 200
    def json(self): return {"Services": []}


def all_widgets(widget):
    yield widget
    for child in widget.children:
        yield from all_widgets(child)


class DisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fake_tk = types.ModuleType("tkinter")
        fake_tk.Tk = fake_tk.Label = fake_tk.Frame = Widget
        fake_tk.Canvas = Canvas
        spec = importlib.util.spec_from_file_location(
            "bus_display_under_test", Path(__file__).parents[1] / "main.py"
        )
        cls.module = importlib.util.module_from_spec(spec)
        with patch.dict("sys.modules", {"tkinter": fake_tk}), patch.dict(
            os.environ, {"API_KEY": "test", "BUS_STOP_CODE_A": "A", "BUS_STOP_CODE_B": "B"}
        ), patch("requests.get", return_value=EmptyResponse()), patch("dotenv.load_dotenv"):
            spec.loader.exec_module(cls.module)

    def setUp(self):
        self.lookup = WorkerDouble()
        lookup_factory = patch.object(self.module, "StopNameLookup", return_value=self.lookup)
        lookup_factory.start()
        self.addCleanup(lookup_factory.stop)

    def app(self, stop_codes=("A", "B")):
        root, worker = Widget(), WorkerDouble()
        return self.module.BusArrivalApp(root, "test", stop_codes, worker=worker), root, worker

    def test_panel_headings_show_each_direction_and_its_configured_code(self):
        app, _, _ = self.app(("01012", "01013"))
        for panel, direction, code, other_code in (
            (app.panels[0], "Downstairs", "01012", "01013"),
            (app.panels[1], "Opposite", "01013", "01012"),
        ):
            texts = [w.cget("text") for w in all_widgets(panel.frame)]
            self.assertIn(direction, texts)
            self.assertIn(code, texts)
            self.assertNotIn(other_code, texts)

    def test_name_results_update_matching_panels_in_any_order(self):
        app, _, _ = self.app(("01012", "01013"))
        self.lookup.updates = [("01013", "Market East"), ("01012", "Market West")]
        app.poll_results()
        for panel, code, heading in (
            (app.panels[0], "01012", "Downstairs · Market West"),
            (app.panels[1], "01013", "Opposite · Market East"),
        ):
            labels = {w.cget("text"): w for w in all_widgets(panel.frame)}
            self.assertIn(heading, labels)
            self.assertGreater(labels[heading].cget("font")[1], labels[code].cget("font")[1])

    def test_startup_settings_reach_stop_headers_and_countdown_widgets(self):
        settings = {
            "API_KEY": "test", "BUS_STOP_CODE_A": "01012", "BUS_STOP_CODE_B": "01013",
            "BUS_STOP_LABEL_A": "Home side", "BUS_STOP_LABEL_B": "Across the road",
            "BUS_STOP_NAME_A": "My stop", "RED_MAX_MINUTES": "3",
            "COUNTDOWN_RED_BG": "#123456", "COUNTDOWN_INK": "#FEDCBA",
        }
        now = datetime.now(timezone.utc)
        arrival_time = (now + timedelta(minutes=3)).isoformat()
        services = parse_services({"Services": [{"ServiceNo": "12", "NextBus": {
            "EstimatedArrival": arrival_time, "Type": "DD",
        }}]})
        root, worker = Widget(), WorkerDouble()
        worker.updates = [StopUpdate(0, services, now)]
        self.lookup.updates = [("01013", "Other stop")]
        with patch.dict(os.environ, settings, clear=True), patch.object(self.module, "load_dotenv"), patch.object(
            self.module, "Tk", return_value=root
        ), patch.object(self.module, "PollingWorker", return_value=worker):
            self.assertEqual(self.module.main(), 0)
        widgets = list(all_widgets(root))
        texts = [w.cget("text") for w in widgets]
        self.assertIn("Home side · My stop", texts)
        self.assertIn("Across the road · Other stop", texts)
        self.assertIn("01012", texts)
        self.assertIn("01013", texts)
        countdown = next(w for w in widgets if w.cget("text") == "3m")
        self.assertEqual(countdown.cget("bg"), "#123456")
        self.assertEqual(countdown.cget("fg"), "#FEDCBA")

    def test_consumer_error_does_not_unschedule_future_updates(self):
        app, root, worker = self.app()
        root.callbacks.clear()
        worker.fail = True
        with self.assertLogs(self.module.LOGGER, level="ERROR"):
            app.poll_results()
        self.assertTrue(any(callback == app.poll_results for _, callback in root.callbacks))
        worker.fail = False
        worker.updates = [StopUpdate(0, (), datetime.now(timezone.utc))]
        app.poll_results()
        self.assertEqual(app.states[0].services, ())

    def test_render_error_does_not_stop_clock_tick_or_other_stop(self):
        app, root, _ = self.app()
        root.callbacks.clear()
        with patch.object(app.panels[0], "render", side_effect=RuntimeError("bad widget")), patch.object(
            app.panels[1], "render", wraps=app.panels[1].render
        ) as healthy_panel, self.assertLogs(self.module.LOGGER, level="ERROR"):
            app.tick()
        self.assertTrue(any(callback == app.tick for _, callback in root.callbacks))
        self.assertEqual(healthy_panel.call_count, 1)

    def test_real_worker_can_wait_for_network_while_ui_keeps_scheduling(self):
        entered, release = threading.Event(), threading.Event()

        def slow_fetch(*args, **kwargs):
            entered.set()
            release.wait(2)
            return ()

        worker = PollingWorker("test", ("A", "B"), fetcher=slow_fetch)
        self.addCleanup(release.set)
        self.addCleanup(worker.stop)
        root = Widget()
        app = self.module.BusArrivalApp(root, "test", ("A", "B"), worker=worker)
        self.assertTrue(entered.wait(1))
        root.callbacks.clear()
        app.tick()
        app.poll_results()
        self.assertEqual(len(root.callbacks), 2)
        self.assertNotEqual(worker.thread.ident, threading.get_ident())
        app.close()
        release.set()
        worker.thread.join(1)
        self.assertFalse(worker.thread.is_alive())

    def test_close_prevents_rescheduling_callbacks(self):
        app, root, worker = self.app()
        app.close()
        root.callbacks.clear()
        app.tick()
        app.poll_results()
        self.assertEqual(root.callbacks, [])
        self.assertTrue(root.destroyed)
        self.assertTrue(worker.stopped)
        self.assertTrue(self.lookup.stopped)

    def test_real_panel_shows_missing_slots_colors_and_dd_icons(self):
        now = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)
        services = parse_services({"Services": [{"ServiceNo": "12",
            "NextBus": {},
            "NextBus2": {"EstimatedArrival": "2026-10-26T11:08:00+08:00", "Type": "DD"},
            "NextBus3": {"EstimatedArrival": "2026-10-26T11:02:00+08:00", "Type": "SD"},
        }]})
        root = Widget()
        panel = self.module.StopPanel(root, "Downstairs")
        state = StopState()
        state.apply(StopUpdate(0, services, now))
        panel.render(state, now)
        widgets = list(all_widgets(root))
        self.assertIn("--", [w.cget("text") for w in widgets])
        dd = next(w for w in widgets if w.cget("text") == "8m")
        self.assertEqual(dd.cget("fg"), "#12442D")
        self.assertFalse(any("(DD)" in str(w.cget("text")) for w in widgets))
        urgent = next(w for w in widgets if w.cget("text") == "2m")
        self.assertEqual(urgent.cget("bg"), "#FF4C4C")
        before = len(widgets)
        for _ in range(100):
            panel.render(state, now)
        self.assertEqual(len(list(all_widgets(root))), before)

    def test_countdown_changes_color_at_each_travel_time_boundary(self):
        cell = self.module.ArrivalCell(Widget())
        arrival = Arrival(datetime(2026, 10, 26, 3, 30, tzinfo=timezone.utc), "DD", 1)
        for minutes, background in (
            (20, "#FFFFFF"), (8, "#FFFFFF"),
            (7, "#79C9FF"), (5, "#79C9FF"),
            (4, "#FFD54F"), (3, "#FFD54F"),
            (2, "#FF4C4C"), (0, "#FF4C4C"),
        ):
            with self.subTest(minutes=minutes):
                cell.render(arrival, arrival.estimated_at - timedelta(minutes=minutes))
                self.assertEqual(cell.label.cget("text"), f"{minutes}m")
                for widget in (cell.frame, cell.content, cell.label, cell.bus_icon, cell.source_icon):
                    self.assertEqual(widget.cget("bg"), background)

    def test_countdown_and_icon_ink_follow_bus_type_and_urgency(self):
        now = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)
        cell = self.module.ArrivalCell(Widget())
        for bus_type, minutes, foreground in (
            ("DD", 8, "#12442D"), ("SD", 8, "#142B60"), ("Other", 8, "#111827"),
            ("DD", 5, "#12442D"), ("SD", 5, "#142B60"), ("Other", 5, "#111827"),
            ("DD", 4, "#111827"), ("SD", 2, "#111827"),
        ):
            with self.subTest(bus_type=bus_type, minutes=minutes):
                cell.render(Arrival(now + timedelta(minutes=minutes), bus_type, 1), now)
                self.assertEqual(cell.label.cget("fg"), foreground)
                self.assertTrue(cell.source_icon.items)
                self.assertEqual(bool(cell.bus_icon.items), bus_type == "DD")
                for canvas in (cell.source_icon, cell.bus_icon):
                    for _, _, options in canvas.items.values():
                        for key in ("outline", "fill"):
                            if key in options:
                                self.assertEqual(options[key], foreground)

    def test_arrival_icons_follow_source_and_hide_for_empty_slots(self):
        now = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)
        state = StopState()
        state.apply(StopUpdate(0, parse_services({"Services": [{"ServiceNo": "12",
            "NextBus": {"EstimatedArrival": "2026-10-26T11:02:00+08:00", "Type": "DD", "Monitored": 0},
            "NextBus2": {"EstimatedArrival": "2026-10-26T11:08:00+08:00", "Type": "DD", "Monitored": 1},
        }]}), now))
        panel = self.module.StopPanel(Widget(), "Downstairs")
        panel.render(state, now)
        scheduled, location, empty = panel.rows["12"][1]
        self.assertEqual(scheduled.source_kind, "scheduled")
        self.assertEqual(location.source_kind, "location")
        self.assertTrue(scheduled.bus_icon.items)
        self.assertEqual(scheduled.label.cget("fg"), "#111827")
        self.assertEqual(empty.source_icon.items, {})
        self.assertEqual(empty.bus_icon.items, {})
        before = scheduled.source_icon.created_total + scheduled.bus_icon.created_total
        for _ in range(100):
            panel.render(state, now)
        self.assertEqual(scheduled.source_icon.created_total + scheduled.bus_icon.created_total, before)

    def test_transient_icon_draw_failure_is_retried_on_next_tick(self):
        now = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)
        arrival = Arrival(datetime(2026, 10, 26, 3, 8, tzinfo=timezone.utc), "DD", 0)
        cell = self.module.ArrivalCell(Widget())
        with patch.object(self.module, "draw_source_icon", side_effect=RuntimeError("temporary draw error")):
            with self.assertRaises(RuntimeError):
                cell.render(arrival, now)
        cell.render(arrival, now)
        self.assertTrue(cell.source_icon.items)

    def test_expired_arrival_removes_vehicle_and_source_icons(self):
        now = datetime(2026, 10, 26, 3, 0, tzinfo=timezone.utc)
        arrival = Arrival(datetime(2026, 10, 26, 3, 8, tzinfo=timezone.utc), "DD", 1)
        cell = self.module.ArrivalCell(Widget())
        cell.render(arrival, now)
        self.assertTrue(cell.bus_icon.items)
        cell.render(arrival, datetime(2026, 10, 26, 3, 10, tzinfo=timezone.utc))
        self.assertEqual(cell.label.cget("text"), "--")
        self.assertEqual(cell.label.cget("bg"), "#f0f0f0")
        self.assertEqual(cell.bus_icon.items, {})
        self.assertEqual(cell.source_icon.items, {})


if __name__ == "__main__":
    unittest.main()
