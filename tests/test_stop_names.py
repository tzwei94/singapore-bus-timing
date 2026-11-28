import threading
import unittest
from unittest.mock import Mock, patch

import requests

from stop_names import StopNameLookup


def directory(*rows):
    response = Mock()
    response.json.return_value = {"value": list(rows)}
    return response


def http_error(status):
    response = requests.Response()
    response.status_code = status
    return requests.HTTPError(response=response)


class StopNameLookupTests(unittest.TestCase):
    def lookup(self, codes):
        lookup = StopNameLookup("test-key", codes)
        self.addCleanup(lookup.stop)
        return lookup

    def finish(self, lookup):
        lookup.thread.join(2)
        self.assertFalse(lookup.thread.is_alive())
        return list(lookup.drain())

    @patch("stop_names.requests.get")
    def test_requests_each_unique_code_and_only_uses_matching_named_stop(self, get):
        get.side_effect = [
            directory(None, {"BusStopCode": "02022", "Description": "Wrong record"},
                      {"BusStopCode": "01012", "Description": " "},
                      {"BusStopCode": "01012", "Description": " Hotel Grand Pacific "}),
            directory({"BusStopCode": "02022", "Description": "Other stop"}),
        ]
        lookup = self.lookup(["01012", "01012", "02022"])
        lookup.start()
        self.assertEqual(self.finish(lookup), [("01012", "Hotel Grand Pacific"),
                                              ("02022", "Other stop")])
        self.assertEqual(list(lookup.drain()), [])
        self.assertEqual([c.kwargs["params"] for c in get.call_args_list],
                         [{"BusStopCode": "01012"}, {"BusStopCode": "02022"}])
        for call in get.call_args_list:
            self.assertEqual(call.args, ("https://datamall2.mytransport.sg/ltaodataservice/BusStops",))
            self.assertEqual(call.kwargs["headers"]["AccountKey"], "test-key")
            self.assertEqual(call.kwargs["timeout"], (3.05, 10))
        lookup.start()
        self.assertEqual(get.call_count, 2)

    @patch("stop_names.requests.get")
    def test_no_request_without_codes(self, get):
        lookup = self.lookup([])
        lookup.start()
        self.assertIsNone(lookup.thread)
        self.assertEqual(list(lookup.drain()), [])
        get.assert_not_called()

    @patch("stop_names.SLOW_RETRY_DELAY", 0)
    @patch("stop_names.RETRY_DELAYS", (0,))
    @patch("stop_names.requests.get")
    def test_long_outage_recovers_and_only_retries_the_unresolved_stop(self, get):
        get.side_effect = [requests.ConnectionError(),
                           directory({"BusStopCode": "02022", "Description": "East"}),
                           requests.Timeout(), http_error(429), http_error(503),
                           directory({"BusStopCode": "01012", "Description": "West"})]
        lookup = self.lookup(["01012", "02022"])
        with self.assertLogs("stop_names", level="WARNING"):
            lookup.start()
            self.assertEqual(self.finish(lookup), [("02022", "East"), ("01012", "West")])
        self.assertEqual([c.kwargs["params"]["BusStopCode"] for c in get.call_args_list],
                         ["01012", "02022", "01012", "01012", "01012", "01012"])

    @patch("stop_names.RETRY_DELAYS", (0,))
    @patch("stop_names.requests.get")
    def test_bad_payload_retries_are_bounded_and_unknown_codes_stay_empty(self, get):
        malformed = Mock()
        malformed.json.return_value = {"value": "unexpected shape"}
        get.side_effect = [malformed, directory(), malformed]
        lookup = self.lookup(["01012", "02022"])
        with self.assertLogs("stop_names", level="WARNING"):
            lookup.start()
            self.assertEqual(self.finish(lookup), [])
        self.assertEqual(get.call_count, 3)

    @patch("stop_names.RETRY_DELAYS", ())
    @patch("stop_names.requests.get")
    def test_bad_credentials_do_not_enter_slow_retries(self, get):
        get.side_effect = http_error(401)
        lookup = self.lookup(["01012"])
        with self.assertLogs("stop_names", level="WARNING"):
            lookup.start()
            self.assertEqual(self.finish(lookup), [])
        self.assertEqual(get.call_count, 1)

    @patch("stop_names.RETRY_DELAYS", ())
    @patch("stop_names.requests.get", side_effect=requests.ConnectionError())
    def test_stop_wakes_worker_during_slow_retry_wait(self, get):
        lookup = self.lookup(["01012"])
        waiting = threading.Event()
        original_wait = lookup.stopped.wait

        def wait(delay):
            if delay > 0:
                waiting.set()
            return original_wait(delay)

        with patch.object(lookup.stopped, "wait", wait), self.assertLogs("stop_names", level="WARNING"):
            lookup.start()
            self.assertTrue(waiting.wait(1))
            lookup.stop()
            self.assertEqual(self.finish(lookup), [])
        self.assertEqual(get.call_count, 1)

    @patch("stop_names.requests.get")
    def test_stop_during_request_returns_before_worker_and_prevents_second_request(self, get):
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)

        def fetch(*args, **kwargs):
            started.set()
            release.wait(2)
            return directory({"BusStopCode": "01012", "Description": "Late response"})

        get.side_effect = fetch
        lookup = self.lookup(["01012", "02022"])
        lookup.start()
        self.assertTrue(started.wait(1))
        lookup.stop()
        self.assertTrue(lookup.thread.is_alive())
        release.set()
        self.assertEqual(self.finish(lookup), [])
        self.assertEqual(get.call_count, 1)
