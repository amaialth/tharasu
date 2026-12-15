"""Sector for every stock in the scan universes (NIFTY 100 and the BSE 250 additions).

`cyclical.SECTOR_MAP` lists only the handful of stocks per sector that the
sector heatmap samples, so most picks (ADANIENT, BHARTIARTL, LT, TITAN,
BOSCHLTD...) fell into "Other". That made the concentration check warn about
an "Other" sector that was really a dozen unrelated industries, and the
learning insights then rated "Sector Concentration (Other)" as a trading edge.

This map adds the rest. `cyclical.SECTOR_MAP` still wins where both list a
stock, so the heatmap and existing sector names don't change.
"""

from __future__ import annotations

_SECTORS: dict[str, list[str]] = {
    "IT": ["NAUKRI", "OFSS", "INDIAMART", "TATAELXSI"],
    "Banks": ["CANBK", "UNIONBANK", "FEDERALBNK", "IDFCFIRSTB", "INDIANB", "YESBANK"],
    "Pharma": ["ABBOTINDIA", "MANKIND", "ZYDUSLIFE", "ALKEM", "BIOCON", "GLENMARK", "IPCA", "SYNGENE"],
    "Healthcare": ["APOLLOHOSP", "MAXHEALTH", "FORTIS", "LALPATHLAB", "METROPOLIS"],
    "Auto": ["BOSCHLTD", "BALKRISIND", "BHARATFORG", "ESCORTS", "EXIDEIND", "MRF"],
    "FMCG": ["TATACONSUM", "VBL", "UBL", "UNITDSPR"],
    "Metal": ["NMDC", "APLAPOLLO", "ADANIENT"],
    "Energy": ["GAIL", "JSWENERGY", "NHPC", "ADANIGREEN", "ADANIPOWER", "GSPL", "HINDPETRO", "PETRONET", "TORNTPOWER"],
    "Realty": [],
    "Finance": ["LICI", "PFC", "RECLTD", "IRFC", "JIOFIN", "SBICARD", "CANFINHOME", "HDFCAMC", "IEX", "L&TFH",
                "LICHSGFIN", "MFSL", "MUTHOOTFIN", "NAM-INDIA", "STARHEALTH", "SUNDARMFIN"],
    "Capital Goods": ["LT", "BEL", "ABB", "SIEMENS", "HAVELLS", "POLYCAB", "ASTRAL", "CGPOWER", "CUMMINSIND",
                      "HAL", "KEI"],
    "Cement": ["ULTRACEMCO", "GRASIM", "AMBUJACEM", "SHREECEM", "RAMCOCEM"],
    "Consumer": ["TITAN", "TRENT", "ASIANPAINT", "BERGEPAINT", "ETERNAL", "ZOMATO", "INDHOTEL", "IRCTC", "PAGEIND",
                 "BATAINDIA", "DIXON", "JUBLFOOD", "KALYANKJIL", "PVRINOX", "RAJESHEXPO", "TRIDENT", "VOLTAS",
                 "WHIRLPOOL", "ZEEL"],
    "Chemicals": ["PIDILITIND", "ATUL", "AARTI", "DEEPAKNTR", "GNFC", "LINDEINDIA", "NAVINFLUOR", "PIIND",
                  "SOLARINDS", "SRF", "SUPREMEIND", "TATACHEM", "UPL"],
    "Telecom": ["BHARTIARTL", "TATACOMM", "TTML"],
    "Infrastructure": ["ADANIPORTS", "CONCOR", "DELHIVERY", "GMRINFRA", "RVNL"],
}

EXTRA_TICKER_TO_SECTOR: dict[str, str] = {t.upper(): sector for sector, tickers in _SECTORS.items() for t in tickers}
