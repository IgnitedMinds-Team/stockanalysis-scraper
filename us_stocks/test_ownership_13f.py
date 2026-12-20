import unittest
from ownership_13f import summarize
class Holdings(unittest.TestCase):
    def test_partial_coverage_and_no_double_count(self):
        period="2026-09-30"
        mapping=[{"cusip":"123456789","verified":True,"period":period,"source":"reviewed issuer class mapping","ticker":"ABC","exchange":"NYSE","cik":1}]
        row={"cusip":"123456789","period":period,"manager_cik":11,"accession":"a","form":"13F-HR","share_type":"SH","discretion":"SOLE","shares":100}
        data=[row,{**row,"manager_cik":12,"accession":"b","shares":20},{**row,"manager_cik":13,"accession":"c","put_call":"PUT"},{**row,"manager_cik":14,"accession":"d","other_manager":"7"},{**row,"manager_cik":15,"accession":"e"},{**row,"manager_cik":15,"accession":"f","form":"13F-HR/A"}]
        out=summarize(data,mapping,period)
        self.assertEqual(out[0]["reported_shares"],120)
        self.assertEqual(out[0]["reporting_managers"],2)
        self.assertNotIn("institutional_holding",out[0])
        self.assertEqual(summarize(data,[{**mapping[0],"verified":False}],period),[])
        self.assertEqual(summarize(data,mapping+[{**mapping[0],"ticker":"XYZ"}],period),[])
