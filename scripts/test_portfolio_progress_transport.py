import base64
import io
import json
import unittest
import urllib.error
from portfolio_progress_transport import publish_portfolio_progress, write_private_json

RID = "11111111-2222-4333-8444-555555555555"
class ProgressTests(unittest.TestCase):
    def test_large_portfolios(self):
        for total in (1, 47, 100):
            writes = {}
            rows = [{"status": "Available", "ticker": str(i), "data": "x" * (1100000 // total + 1024)} for i in range(total)]
            publish_portfolio_progress("fake", RID, total, total, total, 0,
                                       rows + [None, {"status": "Unavailable"}], "research", total, 
                                       writer=lambda token, kind, rid, payload: writes.update({kind: payload}))
            summary = writes["progress"]
            self.assertNotIn("records", summary)
            self.assertLess(len(json.dumps(summary)), 1024)
            self.assertEqual(summary["processed"], total)
            self.assertEqual(summary["research_processed"], total)
            self.assertGreater(len(json.dumps(writes["partials"])), 1000000)
            self.assertEqual(len(writes["partials"]["records"]), total)

    def test_snapshot_failure_keeps_progress(self):
        writes = []
        def writer(token, kind, rid, payload):
            writes.append(kind)
            if kind == "partials":
                raise OSError("synthetic transport failure")
        publish_portfolio_progress("fake", RID, 47, 39, 39, 0, [{"status": "Available"}], writer=writer)
        self.assertEqual(writes, ["progress", "partials"])

    def test_sha_lookup_for_large_object_and_conflict_retry(self):
        requests = []
        def opener(request, timeout):
            requests.append(request)
            if request.get_method() == "GET":
                self.assertEqual(request.headers["Accept"], "application/vnd.github.object+json")
                return io.BytesIO(json.dumps({"sha": "sha"+str(len(requests)), "encoding": "none", "content": ""}).encode())
            body = json.loads(request.data)
            self.assertEqual(body["branch"], "portfolio-runtime-data")
            self.assertEqual(json.loads(base64.b64decode(body["content"]))["request_id"], RID)
            self.assertEqual(body["sha"], "sha"+str(len(requests)-1))
            if len(requests) == 2:
                raise urllib.error.HTTPError(request.full_url, 409, "conflict", {}, None)
            return io.BytesIO(b"{}")
        write_private_json("fake", "partials", RID, {"request_id": RID, "records": ["x"*1100000]}, opener)
        self.assertEqual(len(requests), 4)

if __name__ == "__main__":
    unittest.main()
