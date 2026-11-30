import unittest
from live.cycle import _top_of_book,_net_pct,ArbitrageOpportunity,execute_opportunity

class ScannerTests(unittest.TestCase):
    def test_orderbook_list_levels(self):
        self.assertEqual(_top_of_book({"bids":[["100","2"]],"asks":[["102","3"]]}),(100.0,102.0))
    def test_orderbook_wrapped(self):
        self.assertEqual(_top_of_book({"result":{"bids":[[99,1]],"asks":[[101,1]]}}),(99.0,101.0))
    def test_invalid_book(self):
        self.assertEqual(_top_of_book({}),(0.0,0.0))
    def test_net_is_below_gross(self):
        self.assertLess(_net_pct(100,101),1.0)
    def test_live_fails_closed(self):
        opp=ArbitrageOpportunity("BTCIRT","wallex","nobitex",100,110,1.0)
        result=execute_opportunity(opp,live=True,amount_usdt=10)
        self.assertIn("LIVE_LOCKED",result["error"])
        self.assertFalse(result["executed"])

if __name__=="__main__": unittest.main()
