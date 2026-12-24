import io, unittest, zipfile
from datetime import date
from nasdaq100_13f import eligible_reports,aggregate,security_map,share_figis
class Test13f(unittest.TestCase):
 def test_aggregate(self):
  stream=io.BytesIO()
  with zipfile.ZipFile(stream,'w') as z:
   z.writestr('SUBMISSION.tsv','ACCESSION_NUMBER\tCIK\tSUBMISSIONTYPE\tPERIODOFREPORT\tFILING_DATE\n0000000001-26-000001\t1\t13F-HR\t30-SEP-2026\t10-NOV-2026\n0000000002-26-000001\t2\t13F-HR\t30-SEP-2026\t10-NOV-2026\n0000000002-26-000002\t2\t13F-HR/A\t30-SEP-2026\t12-NOV-2026\n0000000003-26-000003\t3\t13F-HR\t30-SEP-2026\t10-NOV-2026\n')
   z.writestr('INFOTABLE.tsv','ACCESSION_NUMBER\tCUSIP\tSSHPRNAMTTYPE\tSSHPRNAMT\tPUTCALL\tINVESTMENTDISCRETION\tOTHERMANAGER\tFIGI\tNAMEOFISSUER\n0000000001-26-000001\t111111111\tSH\t100\t\tSOLE\t\tBBG000000001\tTEST INC\n0000000002-26-000001\t111111111\tSH\t200\t\tSOLE\t\t\tTEST INC\n0000000003-26-000003\t111111111\tSH\t300\tCALL\tSOLE\t\t\tTEST INC\n0000000003-26-000003\t111111111\tSH\t400\t\tDFND\t1\t\tTEST INC\n')
  with zipfile.ZipFile(stream) as z:
   period,reports,total=eligible_reports(z,date(2026,12,24))
   self.assertEqual(total,3);self.assertEqual(len(reports),2)
   mapper=lambda _s,jobs:[{'data':[{'marketSector':'Equity','securityType':'Common Stock','exchCode':'US','ticker':'TEST','shareClassFIGI':'BBG000000001','figi':'BBG000000001'}]} for _ in jobs]
   mapping,figis=security_map(None,[{'identity':{'ticker':'TEST','source':{'company name':'Test Inc'}}}],z,mapper)
   self.assertEqual(mapping,{'111111111':'TEST'})
   self.assertEqual(aggregate(z,period,reports,mapping),{'TEST':{'shares':100,'manager_count':1}})
if __name__=='__main__':unittest.main()
