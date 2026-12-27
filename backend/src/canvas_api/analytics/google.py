"""Google Analytics Measurement Protocol. Keep the secret out of URLs in HTTP logs."""

import json
from http.client import HTTPSConnection
from urllib.parse import urlencode


class Google:
    def __init__(self, measurement_id: str, secret: str):
        self._query = urlencode({"measurement_id": measurement_id, "api_secret": secret})

    def send(self, body: dict) -> bool:
        conn = HTTPSConnection("www.google-analytics.com", timeout=4)
        try:
            conn.request(
                "POST",
                "/mp/collect?" + self._query,
                json.dumps(body).encode(),
                {"Content-Type": "application/json"},
            )
            response = conn.getresponse()
            response.read()
            return 200 <= response.status < 300
        finally:
            conn.close()
