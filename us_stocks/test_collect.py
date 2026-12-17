import io, unittest
import openpyxl
from collect import universe, clean

class TestUniverse(unittest.TestCase):
    def test_duplicates_and_exchange(self):
        w=openpyxl.Workbook()
        s=w.active;s.title="NASDAQ"
        s.append(["INFORMATION TECHNOLOGY — 2 stocks"])
        header=["Ticker","Company Name","Currency","Country","Exchange"]
        s.append(header);s.append(["AAPL","APPLE INC","USD","US","NASDAQ"])
        s.append(["AAPL","APPLE INC","USD","US","NASDAQ"])
        s.append(["FINANCIALS — 1 stocks",None,None,None,None])
        s.append(header);s.append(["IBM","IBM","USD","US","NASDAQ"])
        t=w.create_sheet("NYSE");t.append(["INFORMATION TECHNOLOGY — 1 stocks"])
        t.append(header);t.append(["IBM","IBM","USD","US","NYSEFLOOR"])
        b=io.BytesIO();w.save(b)
        rows=universe(b.getvalue(),"All")
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[0]["sector"],"INFORMATION TECHNOLOGY")
        self.assertEqual(rows[1]["sector"],"FINANCIALS")
        self.assertFalse(rows[0]["cross_exchange_conflict"])
        self.assertTrue(rows[1]["cross_exchange_conflict"])
        nyse=universe(b.getvalue(),"NYSE")
        self.assertEqual(len(nyse),1)
        self.assertEqual(nyse[0]["exchange"],"NYSE")
        self.assertTrue(nyse[0]["cross_exchange_conflict"])
    def test_nonfinite(self):
        self.assertIsNone(clean(float("nan")))

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
from collect import publish,batch_fingerprint,load_checkpoint,save_checkpoint

class TestPublication(unittest.TestCase):
    def test_retry_and_acknowledgement(self):
        session=Mock()
        transient=Mock(status_code=502)
        success=Mock(status_code=200)
        success.json.return_value={"accepted":True,"count":1}
        session.post.side_effect=[transient,success]
        publish(session,"https://example.invalid", [{"identity":{"ticker":"TEST"}}],sleep=lambda _:None)
        self.assertEqual(session.post.call_count,2)
        self.assertEqual(session.post.call_args_list[0].kwargs["data"],session.post.call_args_list[1].kwargs["data"])
    def test_wrong_acknowledgement(self):
        session=Mock()
        session.post.return_value.status_code=200
        session.post.return_value.json.return_value={"accepted":True,"count":0}
        with self.assertRaises(RuntimeError):
            publish(session,"https://example.invalid",[{}],sleep=lambda _:None)
    def test_checkpoint_roundtrip_and_batch_binding(self):
        rows=[{"exchange":"NASDAQ","ticker":"TEST"}]
        fingerprint=batch_fingerprint(rows,"full")
        with TemporaryDirectory() as d:
            path=Path(d)/"checkpoint.json"
            self.assertEqual(load_checkpoint(path,fingerprint),(set(),set()))
            save_checkpoint(path,fingerprint,{"NASDAQ|TEST"},set())
            self.assertEqual(load_checkpoint(path,fingerprint),({"NASDAQ|TEST"},set()))
            with self.assertRaises(ValueError):
                load_checkpoint(path,batch_fingerprint(rows,"validate"))

    def test_remote_checkpoint_roundtrip(self):
        from collect import remote_checkpoint
        fingerprint="a"*64
        session=Mock()
        session.post.return_value.status_code=200
        session.post.return_value.json.return_value={"checkpoint":{"fingerprint":fingerprint,"completed":["NASDAQ|TEST"],"failed":[]}}
        self.assertEqual(remote_checkpoint(session,"https://example.invalid","resume-test",fingerprint),({"NASDAQ|TEST"},set()))
        self.assertEqual(session.post.call_args.kwargs["json"]["action"],"checkpoint_read")
        remote_checkpoint(session,"https://example.invalid","resume-test",fingerprint,{"NASDAQ|TEST"},set())
        self.assertEqual(session.post.call_args.kwargs["json"]["action"],"checkpoint_write")
        self.assertEqual(session.post.call_args.kwargs["json"]["completed"],["NASDAQ|TEST"])
        with self.assertRaises(ValueError):
            remote_checkpoint(session,"https://example.invalid","resume-test","b"*64)

    def test_direct_publication_acknowledgement(self):
        from unittest.mock import patch
        from collect import direct_publish
        records=[{"identity":{"ticker":"TEST"}}]
        with patch("collect.direct_storage",return_value={"accepted":True,"count":1}) as bridge:
            direct_publish(records)
            bridge.assert_called_once_with({"records":records})
        with patch("collect.direct_storage",return_value={"accepted":True,"count":0}):
            with self.assertRaises(RuntimeError): direct_publish(records)
    def test_direct_checkpoint(self):
        from unittest.mock import patch
        from collect import direct_checkpoint
        fp="a"*64
        with patch("collect.direct_storage",return_value={"checkpoint":{"fingerprint":fp,"completed":["NASDAQ|TEST"],"failed":[]}}) as bridge:
            self.assertEqual(direct_checkpoint("resume",fp),({"NASDAQ|TEST"},set()))
            direct_checkpoint("resume",fp,{"NASDAQ|TEST"},set())
            self.assertEqual(bridge.call_args.args[0]["action"],"checkpoint_write")
