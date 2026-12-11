"""HTTP GET with a timeout, a few retries, and an injectable transport.

Tests pass a transport and never open a socket. The real transport is urllib.
"""

from __future__ import annotations

import urllib.error
import urllib.request

from nfl_advisor.errors import OpsError

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
NWS_UA = "nfl-advisor/0.1 (weekly NFL ratings; public forecast)"

RETRY_STATUSES = (500, 502, 503, 504)


class Response:
    def __init__(self, status, body, url):
        self.status = int(status)
        self.body = body if isinstance(body, str) else body.decode("utf-8", errors="replace")
        self.url = url


class Client:
    def __init__(self, transport=None, timeout=20, attempts=3, sleep=None, polite_delay=0):
        self.transport = transport
        self.timeout = timeout
        self.attempts = attempts
        self.sleep = sleep or (lambda _seconds: None)
        self.polite_delay = polite_delay

    def pause(self):
        if self.polite_delay:
            self.sleep(self.polite_delay)

    def get(self, url, headers):
        last_error = None
        for attempt in range(self.attempts):
            try:
                response = self._once(url, headers)
            except (TimeoutError, OSError) as exc:
                last_error = exc
                if attempt + 1 >= self.attempts:
                    raise OpsError(f"fetch failed for {url}: {exc}") from exc
                self.sleep(0.4 * (attempt + 1))
                continue
            # 429 is the caller's problem (Open-Meteo degrades). Do not hammer it.
            if response.status == 429:
                return response
            if response.status in RETRY_STATUSES:
                last_error = response
                if attempt + 1 >= self.attempts:
                    raise OpsError(f"fetch {url} returned {response.status}")
                self.sleep(0.4 * (attempt + 1))
                continue
            if response.status >= 400:
                raise OpsError(f"fetch {url} returned {response.status}")
            return response
        raise OpsError(f"fetch failed for {url}: {last_error}")

    def _once(self, url, headers):
        if self.transport is not None:
            status, body = self.transport(url, headers)
            return Response(status, body, url)
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return Response(response.status, response.read(), response.geturl())
        except urllib.error.HTTPError as exc:
            return Response(exc.code, exc.read(), url)
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, TimeoutError):
                raise reason
            raise OSError(str(reason)) from exc
