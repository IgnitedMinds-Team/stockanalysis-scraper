import unittest
from unittest.mock import Mock, patch
from full_evidence import enrich

class TestFullEvidence(unittest.TestCase):
    def test_existing_parsers_on_same_verified_issuer(self):
        e={'status':'ok','ticker':'TEST','exchange':'NASDAQ','cik':1,'annual':{'2024-12-31':{'Total Revenue':{},'Net Income':{}}},'native_financial_evidence':{'EUR':{'annual':{'2025-12-31':{'Total Revenue':{},'Net Income':{}}}}}}
        edgar=Mock()
        with patch('full_evidence.collect_precision',return_value={'cik':1}) as p,patch('full_evidence.collect_research',return_value={'cik':1}) as r:
            result=enrich(edgar,{'ticker':'TEST','exchange':'NASDAQ'},e)
            p.assert_called_once_with(edgar.last_facts,1,'EUR',['2025-12-31'])
            r.assert_called_once_with(edgar,1,'TEST','NASDAQ',False,sub=edgar.last_submissions)
            self.assertEqual(result['metric_precision'],{'cik':1})
            self.assertEqual(result['sec_research'],{'cik':1})
    def test_unverified_issuer_not_enriched(self):
        with patch('full_evidence.collect_research') as r:
            evidence={'status':'identity_unverified'}
            self.assertEqual(enrich(Mock(),{'ticker':'TEST','exchange':'NYSE'},evidence),evidence)
            r.assert_not_called()
    def test_optional_evidence_failure_keeps_verified_financials(self):
        evidence={'status':'ok','ticker':'TEST','exchange':'NYSE','cik':1,'annual':{'2025-12-31':{}}}
        with patch('full_evidence.collect_research',side_effect=RuntimeError),patch('full_evidence.collect_precision',side_effect=RuntimeError):
            self.assertEqual(enrich(Mock(),{'ticker':'TEST','exchange':'NYSE'},evidence),evidence)
            self.assertNotIn('sec_research',evidence)
