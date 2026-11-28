"""Look up the two stop headings independently of arrival polling."""

import logging
import queue
import threading
from itertools import chain, repeat

import requests

from bus_data import REQUEST_TIMEOUT, error_summary

LOGGER = logging.getLogger(__name__)
BUS_STOPS_URL = "https://datamall2.mytransport.sg/ltaodataservice/BusStops"
RETRY_DELAYS = (5, 30)
SLOW_RETRY_DELAY = 300


def _is_transient(error):
    if isinstance(error, requests.HTTPError) and error.response is not None:
        status = error.response.status_code
        return status in (408, 429) or 500 <= status < 600
    return isinstance(error, (requests.ConnectionError, requests.Timeout))


class StopNameLookup:
    def __init__(self, api_key, stop_codes):
        self.api_key = api_key
        self.codes = tuple(dict.fromkeys(stop_codes))
        self.results = queue.Queue()
        self.stopped = threading.Event()
        self.thread = None

    def start(self):
        if self.codes and self.thread is None and not self.stopped.is_set():
            self.thread = threading.Thread(target=self._run, name="bus-stop-names", daemon=True)
            self.thread.start()

    def stop(self):
        self.stopped.set()

    def drain(self):
        while True:
            try:
                yield self.results.get_nowait()
            except queue.Empty:
                return

    def _run(self):
        pending = self.codes
        delays = chain((0,), RETRY_DELAYS, repeat(SLOW_RETRY_DELAY))
        for attempt, delay in enumerate(delays):
            if not pending or self.stopped.wait(delay):
                return
            failed = []
            for code in pending:
                if self.stopped.is_set():
                    return
                try:
                    name = self._fetch_name(code)
                except (requests.RequestException, ValueError) as error:
                    LOGGER.warning("Stop name lookup failed for %s: %s", code, error_summary(error))
                    if attempt < len(RETRY_DELAYS) or _is_transient(error):
                        failed.append(code)
                else:
                    if name and not self.stopped.is_set():
                        self.results.put((code, name))
            pending = failed

    def _fetch_name(self, code):
        response = requests.get(
            BUS_STOPS_URL,
            params={"BusStopCode": code},
            headers={"AccountKey": self.api_key, "accept": "application/json"},
            timeout=REQUEST_TIMEOUT,
            allow_redirects=False,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("value"), list):
            raise ValueError("Response has no bus stop list")
        for row in payload["value"]:
            if isinstance(row, dict) and row.get("BusStopCode") == code:
                name = row.get("Description")
                if isinstance(name, str) and name.strip():
                    return name.strip()
        return None
