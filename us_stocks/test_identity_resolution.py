import unittest
from unittest.mock import Mock
from edgar import Edgar

class IdentityResolutionTests(unittest.TestCase):
    def setUp(self):
        self.edgar=Edgar("Test test@example.com")
        self.edgar.index=[]
        self.edgar.alternative_index=[{"ticker":"ABC","cik_str":123}]
        self.row={"ticker":"ABC","exchange":"NASDAQ"}
        self.edgar.get=Mock(return_value={"cik":"123","tickers":["ABC"],"exchanges":["Nasdaq Global Market"]})

    def test_verified_fallback(self):
        self.assertEqual(self.edgar.cik(self.row),123)

    def test_wrong_exchange(self):
        self.edgar.get.return_value["exchanges"]=["NYSE"]
        self.assertIsNone(self.edgar.cik(self.row))

    def test_ambiguous_candidates(self):
        self.edgar.alternative_index.append({"ticker":"ABC","cik_str":456})
        self.assertIsNone(self.edgar.cik(self.row))
        self.edgar.get.assert_not_called()

    def test_cross_exchange_conflict(self):
        self.row["cross_exchange_conflict"]=True
        self.assertIsNone(self.edgar.cik(self.row))
        self.edgar.get.assert_not_called()

    def test_exact_alias(self):
        self.edgar.index=[{"ticker":"ABC","cik":123,"exchange":"NASDAQ Capital Market"}]
        self.assertEqual(self.edgar.cik(self.row),123)
        self.edgar.get.assert_not_called()

    def test_wrong_cik(self):
        self.edgar.get.return_value["cik"]="456"
        self.assertIsNone(self.edgar.cik(self.row))

    def test_missing_ticker_reason(self):
        self.edgar.alternative_index=[]
        self.assertEqual(self.edgar.collect(self.row),
                         {"status":"identity_unverified","identity_reason":"ticker_not_in_sec_indexes"})
        self.edgar.get.assert_not_called()

    def test_primary_exchange_conflict_reason(self):
        self.edgar.index=[{"ticker":"ABC","cik":123,"exchange":"NYSE"}]
        self.assertEqual(self.edgar.collect(self.row)["identity_reason"],"primary_exchange_mismatch")
        self.edgar.get.assert_not_called()

    def test_submissions_exchange_reason(self):
        self.edgar.get.return_value["exchanges"]=["NYSE"]
        self.assertEqual(self.edgar.collect(self.row)["identity_reason"],"submissions_ticker_exchange_mismatch")


    def test_retired_sysco_cik_is_never_reused(self):
        row={"exchange":"NYSE","ticker":"SYY","cik":96021}
        self.edgar.index=[dict(row)]
        self.edgar.alternative_index=[]
        self.assertEqual(self.edgar.collect(row)["identity_reason"],"successor_listing_pending")
        self.edgar.alternative_index=[{"ticker":"SYY","cik_str":123}]
        sub={"cik":"0000000123","tickers":["SYY"],"exchanges":["NYSE"],"name":"Other Corp"}
        self.edgar.get.side_effect=[sub,{"cik":123,"facts":{}}]
        self.assertEqual(self.edgar.collect(row)["identity_reason"],"issuer_change_requires_review")
        sub["name"]="Sysco Holdings Corporation"
        self.edgar.get.side_effect=[sub,{"cik":123,"facts":{}}]
        self.assertEqual(self.edgar.collect(row)["cik"],123)

    def test_conflicting_submission_has_specific_reason(self):
        self.edgar.index=[{**self.row,"cik":123}]
        self.edgar.get.side_effect=[{"cik":123,"tickers":["ABC"],"exchanges":["NYSE"]},{"cik":123}]
        self.assertEqual(self.edgar.collect(self.row)["identity_reason"],"submissions_ticker_exchange_mismatch")
