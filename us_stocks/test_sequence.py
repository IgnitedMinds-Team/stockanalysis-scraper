import unittest
from collect_sequence import plan, integer_input

class TestSequence(unittest.TestCase):
    def test_existing_checkpoint_and_deterministic_next_ids(self):
        expected=[(325,"us-batch-004"),(525,"us-batch-004-o525"),(725,"us-batch-004-o725")]
        self.assertEqual(plan(5077,325,200,3,"us-batch-004"),expected)
        self.assertEqual(plan(5077,325,200,3,"us-batch-004"),expected)
    def test_final_partial_batch(self):
        self.assertEqual(plan(510,400,200,5,"end"),[(400,"end")])
    def test_limits(self):
        for args in [(100,0,201,1,"x"),(100,0,10,6,"x"),(100,100,10,1,"x"),(100,0,10,1,"bad/id"),(100,0,10,2,"x"*64)]:
            with self.assertRaises(ValueError): plan(*args)

class TestDispatchIntegers(unittest.TestCase):
    def test_integer_and_decimal_serialization(self):
        for raw, expected in [("200",200),("200.0",200),("5.0",5),("1525.0",1525),("0.00",0)]:
            self.assertEqual(integer_input(raw),expected)
    def test_reject_fractional_or_invalid(self):
        for raw in ["200.5","5.01","-1","1e3","NaN","inf","",None]:
            with self.assertRaises(ValueError):
                integer_input(raw)

class TestSequenceRecovery(unittest.TestCase):
    def execute(self, effects):
        import os
        from unittest.mock import patch
        from collect_sequence import run
        env={"US_UNIVERSE_PATH":"unused","BATCH_SIZE":"200","OFFSET":"2525","BATCH_COUNT":"5","COLLECTION_ID":"us-batch-011"}
        calls=[]
        def collect_batch():
            calls.append((os.environ["OFFSET"],os.environ["COLLECTION_ID"]))
            effect=effects[len(calls)-1]
            if effect is not None: raise effect
        with patch.dict(os.environ,env,clear=True), patch("collect_sequence.Path.read_bytes",return_value=b""), patch("collect_sequence.universe",return_value=[None]*5077), patch("collect_sequence.main",side_effect=collect_batch):
            try:
                run()
            except (SystemExit,RuntimeError) as exc:
                return calls,exc
        return calls,None

    def test_record_failure_continues_remaining_batches_but_fails_run(self):
        calls,error=self.execute([None,None,SystemExit(1),None,None])
        self.assertEqual([x[0] for x in calls],["2525","2725","2925","3125","3325"])
        self.assertEqual(calls[2][1],"us-batch-011-o2925")
        self.assertIsInstance(error,SystemExit)
        self.assertEqual(error.code,1)

    def test_storage_exception_stops_immediately(self):
        calls,error=self.execute([None,RuntimeError("storage failure"),None,None,None])
        self.assertEqual(len(calls),2)
        self.assertIsInstance(error,RuntimeError)

    def test_successful_sequence(self):
        calls,error=self.execute([None]*5)
        self.assertEqual(len(calls),5)
        self.assertIsNone(error)
