"""Scoped GitHub Actions OIDC authentication for the EquiSight history API."""
import base64
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

HISTORY_API = "https://ignited-minds.de/stockanalysis/api/history"
AUDIENCE = HISTORY_API

class HistoryAuthenticationError(RuntimeError):
    """Authentication failed; abort before writing any refreshed data."""
    def __init__(self, reason):
        self.reason = reason
        super().__init__(reason)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

class HistoryClient:
    def __init__(self, *, opener=None, clock=time.time):
        self.open = opener or urllib.request.build_opener(NoRedirect()).open
        self.clock = clock
        self.lock = threading.Lock()
        self.token = ""
        self.expires = 0

    def _identity(self):
        with self.lock:
            if self.token and self.expires > self.clock() + 45:
                return self.token
            endpoint = os.getenv("ACTIONS_ID_TOKEN_REQUEST_URL", "")
            credential = os.getenv("ACTIONS_ID_TOKEN_REQUEST_TOKEN", "")
            parsed = urllib.parse.urlsplit(endpoint)
            if (not credential or parsed.scheme != "https" or not parsed.hostname
                    or not parsed.hostname.endswith(".actions.githubusercontent.com")
                    or parsed.username or parsed.password or parsed.port not in (None, 443)
                    or parsed.fragment):
                raise HistoryAuthenticationError("oidc_identity_unavailable")
            query = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True)
            query = [(k, v) for k, v in query if k != "audience"]
            query.append(("audience", AUDIENCE))
            endpoint = urllib.parse.urlunsplit(parsed._replace(query=urllib.parse.urlencode(query)))
            req = urllib.request.Request(endpoint, headers={"Authorization": "Bearer " + credential, "Accept": "application/json"})
            try:
                with self.open(req, timeout=15) as response:
                    token = json.load(response)["value"]
                parts = token.split(".")
                if len(parts) != 3:
                    raise ValueError("Invalid identity")
                payload = parts[1] + "=" * (-len(parts[1]) % 4)
                expiry = json.loads(base64.urlsafe_b64decode(payload))["exp"]
                if not isinstance(expiry, int) or expiry <= self.clock() + 45:
                    raise ValueError("Expired identity")
            except Exception:
                raise HistoryAuthenticationError("oidc_identity_unavailable") from None
            self.token, self.expires = token, expiry
            return token

    def _request(self, body):
        token = self._identity()
        req = urllib.request.Request(HISTORY_API, data=json.dumps(body).encode("utf-8"),
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                     "Accept": "application/json", "User-Agent": "StockAnalysisResearchBot/1.0"}, method="POST")
        try:
            return self.open(req, timeout=35)
        except urllib.error.HTTPError as error:
            if error.code == 401:
                error.close()
                raise HistoryAuthenticationError("service_identity_rejected") from None
            raise

    def preflight(self):
        # A successful probe authenticates without accessing Screener or modifying data.
        try:
            with self._request({"history_auth_probe": True}) as response:
                if response.status != 204:
                    raise HistoryAuthenticationError("probe_failed")
        except HistoryAuthenticationError:
            raise
        except Exception:
            raise HistoryAuthenticationError("probe_failed") from None

    def fetch(self, url):
        with self._request({"url": url}) as response:
            return json.load(response)
