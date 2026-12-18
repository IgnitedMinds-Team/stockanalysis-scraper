import unittest
from edgar import annual_facts, quarterly_facts, native_financial_evidence

def f(start,end,val,filed,acc='0000000001-25-000001',form='10-Q',fp='Q2'):
    x=dict(end=end,val=val,filed=filed,accn=acc,form=form,fp=fp)
    if start: x['start']=start
    return x
def body(tags,tax='us-gaap',unit='USD'):
    return {'facts':{tax:{k:{'units':{unit:v}} for k,v in tags.items()}}}

class CombinedRecovery(unittest.TestCase):
    def test_ytd_reconstruction_and_no_eps(self):
        q1=f('2024-01-01','2024-03-31',25,'2024-05-01',fp='Q1')
        h1=f('2024-01-01','2024-06-30',60,'2024-08-01')
        q=quarterly_facts(body({'Revenues':[q1,h1],'NetCashProvidedByUsedInOperatingActivities':[q1,h1]}))['2024-06-30']
        self.assertEqual(q['Total Revenue']['value'],35)
        self.assertEqual(q['Operating Cash Flow']['start'],'2024-04-01')
        self.assertEqual(q['Total Revenue']['inputs'][1]['value'],25)
        eps=quarterly_facts(body({'EarningsPerShareBasic':[q1,h1]},unit='USD/shares'))
        self.assertNotIn('2024-06-30',eps)
    def test_direct_quarter_wins_and_future_restatement_excluded(self):
        q1=f('2024-01-01','2024-03-31',25,'2024-05-01',fp='Q1')
        h1=f('2024-01-01','2024-06-30',60,'2024-08-01')
        late=dict(q1,val=50,filed='2024-09-01')
        direct=dict(h1,start='2024-04-01',val=36)
        self.assertEqual(quarterly_facts(body({'Revenues':[q1,h1,late]}))['2024-06-30']['Total Revenue']['value'],35)
        self.assertEqual(quarterly_facts(body({'Revenues':[q1,h1,direct]}))['2024-06-30']['Total Revenue']['value'],36)
    def test_no_cross_tag_or_fiscal_start(self):
        q1=f('2024-01-01','2024-03-31',25,'2024-05-01')
        h1=f('2024-01-01','2024-06-30',60,'2024-08-01')
        self.assertNotIn('2024-06-30',quarterly_facts(body({'Revenues':[h1],'SalesRevenueNet':[q1]})))
        self.assertNotIn('2024-06-30',quarterly_facts(body({'Revenues':[dict(q1,start='2023-12-01'),h1]})))
    def test_balance_and_bank_facts(self):
        rev=f('2024-01-01','2024-12-31',100,'2025-02-01',form='10-K',fp='FY')
        inst={k:v for k,v in rev.items() if k!='start'}
        a=annual_facts(body({'Revenues':[rev],'DebtCurrent':[dict(inst,val=20)],'LongTermDebtNoncurrent':[dict(inst,val=40)],'Deposits':[dict(inst,val=300)],'LoansAndLeasesReceivableNetReportedAmount':[dict(inst,val=200)]}))['2024-12-31']
        self.assertEqual(a['Current Debt']['value'],20)
        self.assertEqual(a['Net Loans']['value'],200)
        self.assertEqual(a['Deposits']['value'],300)
    def test_native_borrowings(self):
        rev=f('2024-01-01','2024-12-31',100,'2025-02-01',form='20-F',fp='FY')
        inst={k:v for k,v in rev.items() if k!='start'}
        a=native_financial_evidence(body({'Revenue':[rev],'CurrentBorrowings':[dict(inst,val=20)],'NoncurrentBorrowings':[dict(inst,val=40)]},'ifrs-full','EUR'))['EUR']['annual']['2024-12-31']
        self.assertEqual(a['Current Debt']['unit'],'EUR')
        self.assertEqual(a['Long Term Debt Noncurrent']['value'],40)

    def test_common_filing_debt_and_sic(self):
        from edgar import normalize_sic
        rev=f('2024-01-01','2024-12-31',100,'2025-02-01',form='10-K',fp='FY')
        inst={k:v for k,v in rev.items() if k!='start'}
        latest=dict(inst,accn='0000000001-25-000002',filed='2025-03-01',val=100)
        tags={'Revenues':[rev],'StockholdersEquity':[dict(inst,val=100),latest],
              'LongTermDebt':[dict(inst,val=40)],'ShortTermBorrowings':[dict(inst,val=20)]}
        proof=annual_facts(body(tags))['2024-12-31']['Aligned Borrowings']
        self.assertEqual(sum(x['value'] for x in proof['components']),60)
        self.assertEqual(proof['equity']['accession'],inst['accn'])
        self.assertEqual(normalize_sic('100'),'0100')
        self.assertIsNone(normalize_sic('0'))
        tags['ShortTermBorrowings'].append(dict(inst,val=21))
        self.assertNotIn('Aligned Borrowings',annual_facts(body(tags))['2024-12-31'])

    def test_sector_standard_tags(self):
        rev=f('2024-01-01','2024-12-31',100,'2025-02-01',form='10-K',fp='FY')
        a=annual_facts(body({'OperatingLeaseLeaseIncome':[rev],'OtherUnderwritingExpense':[rev]}))['2024-12-31']
        self.assertEqual(a['Rental Lease Income']['value'],100)
        self.assertEqual(a['Other Underwriting Expense']['value'],100)
