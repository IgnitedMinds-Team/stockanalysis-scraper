import base64
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

import history_service_client as svc

class Response(io.BytesIO):
    def __init__(self, value=None, status=200):
        super().__init__(json.dumps(value).encode())
        self.status = status

def jwt(expiry):
    middle = base64.urlsafe_b64encode(json.dumps({"exp": expiry}).encode()).decode().rstrip("=")
    return "header." + middle + ".signature"

class ServiceClientTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.calls = []
        self.env = patch.dict(os.environ, {"ACTIONS_ID_TOKEN_REQUEST_URL":
            "https://pipelines.actions.githubusercontent.com/token?api-version=2", "ACTIONS_ID_TOKEN_REQUEST_TOKEN": "request-credential"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def opener(self, req, timeout):
        self.calls.append(req)
        if req.full_url.startswith("https://pipelines.actions.githubusercontent.com/"):
            return Response({"value": jwt(self.now + 300)})
        if json.loads(req.data).get("history_auth_probe"):
            return Response(status=204)
        return Response({"fields": {"eps": 1}})

    def test_scoped_audience_preflight_cache_and_renewal(self):
        c = svc.HistoryClient(opener=self.opener, clock=lambda: self.now)
        c.preflight()
        self.assertEqual(c.fetch("company"), {"fields": {"eps": 1}})
        self.assertEqual(len(self.calls), 3)
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(self.calls[0].full_url).query)
        self.assertEqual(qs["audience"], [svc.AUDIENCE])
        self.assertEqual(self.calls[0].get_header("Authorization"), "Bearer request-credential")
        self.assertEqual(self.calls[1].full_url, svc.HISTORY_API)
        self.assertTrue(self.calls[1].get_header("Authorization").startswith("Bearer header."))
        self.assertNotIn("request-credential", self.calls[1].get_header("Authorization"))
        self.now += 270
        c.fetch("company")
        self.assertEqual(len(self.calls), 5)

    def test_missing_identity_does_not_call_api(self):
        with patch.dict(os.environ, {"ACTIONS_ID_TOKEN_REQUEST_TOKEN": ""}):
            with self.assertRaisesRegex(svc.HistoryAuthenticationError, "oidc_identity_unavailable"):
                svc.HistoryClient(opener=self.opener, clock=lambda: self.now).preflight()
        self.assertEqual(self.calls, [])

    def test_wrong_identity_origin_rejected(self):
        with patch.dict(os.environ, {"ACTIONS_ID_TOKEN_REQUEST_URL": "https://attacker.example/token"}):
            with self.assertRaises(svc.HistoryAuthenticationError):
                svc.HistoryClient(opener=self.opener, clock=lambda: self.now).preflight()
        self.assertEqual(self.calls, [])

    def test_rejected_api_identity_aborts(self):
        def rejected(req, timeout):
            if req.full_url == svc.HISTORY_API:
                raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO())
            return self.opener(req, timeout)
        with self.assertRaisesRegex(svc.HistoryAuthenticationError, "service_identity_rejected"):
            svc.HistoryClient(opener=rejected, clock=lambda: self.now).preflight()

    def test_redirect_never_forwards_bearer(self):
        self.assertIsNone(svc.NoRedirect().redirect_request(None, None, 302, "", {}, "https://attacker.example"))

class SanitizedProgressTests(unittest.TestCase):
    def test_public_diagnostics_are_allowlisted(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            script=root/"fake.py"
            script.write_text("print('synthetic-secret-must-not-leak')\nprint('SAFE_HISTORY_AUTH_FAILED service_identity_rejected')\nprint('SAFE_HISTORY_FAILURE extraction_failed 2')\n")
            runner=Path(__file__).with_name("safe_progress.py")
            result=subprocess.run([sys.executable,str(runner),"--engine","history","--log",str(root/"private.jsonl"),"--error-log",str(root/"raw.log"),str(script)], capture_output=True,text=True,check=True)
            self.assertNotIn("synthetic-secret-must-not-leak",result.stdout)
            self.assertIn("History API rejected service identity",result.stdout)
            self.assertIn("extraction_failed (2 companies)",result.stdout)

THEMES = ["AI", "Cybersecurity", "Recycling", "Electronics", "Manufacturing PLI", "Precision Engineering", "Railways"]
SCRIPT = str(Path(__file__).with_name("refresh-all-financials.py").resolve())

class FakeHistory:
    def __init__(self, fail=False):
        self.fail = fail
        self.calls = []
    def preflight(self):
        if self.fail:
            raise svc.HistoryAuthenticationError("service_identity_rejected")
    def fetch(self, url):
        self.calls.append(url)
        points = [{"period": "Mar 2026", "value": 10}]
        return {"fields": {"sales_history": points, "profit_history": points, "opm_history": points, "eps_history": points},
                "source_url": url, "financial_basis": "standalone", "financial_source_current": True}

class ThemeRegression(unittest.TestCase):
    def run_theme(self, theme, fail=False):
        with tempfile.TemporaryDirectory() as directory:
            cwd = os.getcwd()
            os.chdir(directory)
            try:
                Path("data").mkdir()
                paths = [Path("data/investments-2026-10-16.json"), Path("original-screener-stocks.json")]
                rows = [{"company": f"{t}-{i}", "theme": t, "screener_url": f"https://www.screener.in/company/{n*16+i+100}/",
                         "eps": 5} for n,t in enumerate(THEMES) for i in range(16)]
                original = json.dumps(rows)
                for p in paths: p.write_text(original)
                fake = FakeHistory(fail)
                with patch.object(svc, "HistoryClient", return_value=fake), patch.dict(os.environ, {
                    "REFRESH_THEMES": theme, "REFRESH_COMPANIES": "[]", "GITHUB_TOKEN": "", "REQUEST_ID": "",
                    "INCREMENTAL_REFRESH": "false"}), contextlib.redirect_stdout(io.StringIO()) as log:
                    if fail:
                        with self.assertRaises(SystemExit):
                            runpy.run_path(SCRIPT, run_name="__main__")
                        self.assertEqual(fake.calls, [])
                        for p in paths: self.assertEqual(p.read_text(), original)
                        self.assertFalse(Path("data/financial-refresh-status.json").exists())
                        self.assertIn("SAFE_HISTORY_AUTH_FAILED service_identity_rejected", log.getvalue())
                    else:
                        runpy.run_path(SCRIPT, run_name="__main__")
                        report = json.loads(Path("data/financial-refresh-status.json").read_text())
                        self.assertEqual((report["total"], report["updated"], report["failed"]), (16, 16, 0))
                        self.assertEqual(len(fake.calls), 16)
                        for p in paths:
                            results = json.loads(p.read_text())
                            self.assertEqual(len(results), 112)
                            for result in results:
                                self.assertEqual("history_refreshed_at" in result, result["theme"] == theme)
                                if result["theme"] != theme: self.assertEqual(result["eps"], 5)
            finally:
                os.chdir(cwd)

    def test_each_theme_isolated(self):
        for theme in THEMES:
            with self.subTest(theme=theme):
                self.run_theme(theme)

    def test_auth_failure_preserves_previous_data(self):
        self.run_theme("Cybersecurity", fail=True)

if __name__ == "__main__":
    unittest.main()
