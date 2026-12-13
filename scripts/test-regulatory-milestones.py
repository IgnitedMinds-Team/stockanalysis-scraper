"""Regression tests for issuer incorporation evidence."""
import importlib.util
from pathlib import Path
import unittest

spec=importlib.util.spec_from_file_location("milestones",Path(__file__).with_name("enrich-regulatory-milestones.py"))
m=importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

class IncorporationTests(unittest.TestCase):
    def test_exact_issuer(self):
        result=m.extract("Optiemus Infracom Limited was incorporated on January 1, 1993.", "Optiemus Infracom Limited")
        self.assertEqual([x[0] for x in result],["1993-01-01"])
    def test_subsidiary_false_positive(self):
        text="OPTIEMUS INFRACOM LIMITED. SUBSIDIARIES, JOINT VENTURES AND ASSOCIATE COMPANIES During the year, a new Joint Venture cum subsidiary Company viz. Bharat Innovative Glass Technologies Private Limited has been formed/incorporated on October 04, 2023."
        self.assertEqual(m.extract(text,"Optiemus Infracom Limited"),[])
    def test_other_issuer(self):
        self.assertEqual(m.extract("Optiemus Infracom Limited reported that Other Entity Limited was incorporated on 4 October 2023.","Optiemus Infracom Limited"),[])
    def test_listing_not_incorporation(self):
        self.assertEqual(m.extract("Optiemus Infracom Limited was listed on 4 October 2023.","Optiemus Infracom Limited"),[])
    def test_cin_year_conflict(self):
        self.assertEqual(m.extract("Optiemus Infracom Limited was incorporated on 4 October 2023.","Optiemus Infracom Limited","L64200DL1993PLC054086"),[])
if __name__=="__main__":unittest.main()
