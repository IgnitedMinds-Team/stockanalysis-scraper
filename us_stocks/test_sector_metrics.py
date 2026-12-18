import unittest
from sector_metrics import extract, selected_filings, reviewed

FILING=dict(annual=True,end="2025-12-31",filed="2026-03-01",accession="0000000001-26-000001",source="https://www.sec.gov/Archives/edgar/data/1/000000000126000001/test.htm")
def context(id="annual",cik=1,dimension="",period="<xbrli:startDate>2025-01-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate>"):
    return f'<xbrli:context id="{id}"><xbrli:entity><xbrli:identifier scheme="http://www.sec.gov/CIK">{cik:010d}</xbrli:identifier>{dimension}</xbrli:entity><xbrli:period>{period}</xbrli:period></xbrli:context>'
UNITS='<xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit><xbrli:unit id="usd"><xbrli:measure>iso4217:USD</xbrli:measure></xbrli:unit>'
def fact(tag,value,ctx="annual",unit="pure",scale="-2",extra=""):
    return f'<ix:nonFraction name="{tag}" contextRef="{ctx}" unitRef="{unit}" scale="{scale}" format="ixt:num-dot-decimal" {extra}>{value}</ix:nonFraction>'

class SectorMetrics(unittest.TestCase):
    def test_exact_consolidated_metrics(self):
        html=context()+UNITS+fact("test:NetInterestMargin","2.50")
        data=extract(html,1,"6021",FILING)
        self.assertEqual(data["nim"]["value"],2.5)
        self.assertEqual(data["nim"]["source"],FILING["source"])
        self.assertEqual(extract(html,1,"6798",FILING),{})
    def test_exclude_dimensions_wrong_entity_wrong_period(self):
        for c in [context(dimension='<xbrli:segment><xbrldi:explicitMember dimension="foo:Axis">foo:Bank</xbrldi:explicitMember></xbrli:segment>'),context(cik=2),context(period="<xbrli:startDate>2025-10-01</xbrli:startDate><xbrli:endDate>2025-12-31</xbrli:endDate>")]:
            self.assertEqual(extract(c+UNITS+fact("test:NetInterestMargin","2.50"),1,"6021",FILING),{})
    def test_conflict_units_and_per_share_rejected(self):
        base=context()+UNITS
        self.assertEqual(extract(base+fact("test:CombinedRatio","87.4")+fact("test:CombinedRatio","90"),1,"6331",FILING),{})
        self.assertEqual(extract(base+fact("test:FundsFromOperationsPerShare","4.25",unit="usd",scale="0"),1,"6798",FILING),{})
        self.assertEqual(extract(base+fact("test:FundsFromOperations","4.25",unit="pure",scale="0"),1,"6798",FILING),{})
    def test_scale_and_sign(self):
        html=context()+UNITS+fact("test:FundsFromOperations","1,250",unit="usd",scale="3",extra='sign="-"')
        self.assertEqual(extract(html,1,"6798",FILING)["ffo"]["value"],-1250000)
    def test_instant_and_quarter(self):
        instant=context("instant",period="<xbrli:instant>2025-12-31</xbrli:instant>")
        html=instant+UNITS+fact("us-gaap:CommonEquityTierOneCapitalRatio","14.6",ctx="instant")
        self.assertEqual(extract(html,1,"6021",FILING)["cet1_ratio"]["value"],14.6)
        self.assertEqual(extract(context()+UNITS+fact("us-gaap:CommonEquityTierOneCapitalRatio","14.6"),1,"6021",FILING),{})
    def test_reviewed_exact_identity_accession_period(self):
        f={**FILING,"accession":"0000726728-26-000011"}
        self.assertEqual(reviewed(726728,f)["affo"]["value"],3885898000)
        self.assertEqual(reviewed(1,f),{})
        self.assertEqual(reviewed(726728,{**f,"end":"2024-12-31"}),{})
    def test_select_latest_valid_filing(self):
        recent={"form":["10-K","10-Q","10-K"],"filingDate":["2026-02-01","2026-05-01","2025-02-01"],"accessionNumber":["0000000001-26-000001","0000000001-26-000002","0000000001-25-000001"],"primaryDocument":["annual.htm","quarter.htm","old.htm"],"reportDate":["2025-12-31","2026-03-31","2024-12-31"]}
        selected=selected_filings({"filings":{"recent":recent}},1)
        self.assertEqual({x["end"] for x in selected},{"2025-12-31","2026-03-31"})
