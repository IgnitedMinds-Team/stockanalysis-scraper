import unittest
from collect_sequence import plan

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
