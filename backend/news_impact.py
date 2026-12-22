"""How much a news story could move Indian share prices: high, medium or low.

Plain rules on the headline, so it is free, instant and can say why. They were
written against real headlines from the app's feeds and have not been measured
against price moves: treat the level as "read this first", not as a signal.
Nothing in the recommender, the watcher or the paper-trade rules reads it.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from backend.stock_list import NSE_STOCKS
from backend.watcher_screen import ALIASES, GENERIC

MAX_AGE_DAYS = 3           # older than this is already in the price
BIG_MOVE, MOVE = 10, 5     # percent, for one company


def _rx(pattern: str) -> re.Pattern:
    return re.compile(rf"\b(?:{pattern})", re.IGNORECASE)


# Lists, tips, chart patterns and forecasts report nothing new, however dramatic the wording.
NOISE = _rx(
    r"stocks? to (?:buy|watch|sell)|(?:top|best) (?:stock )?picks|(?:do you )?own any\b|do you own|penny stocks?|multibagger|"
    r"among (?:the )?(?:top )?\d+|these \d+|\d+ (?:\w+[ -]){0,3}(?:stocks|shares|ipos|etfs)\b|this (?:\w+[ -]){0,3}(?:stock|share)\b|"
    r"prediction|marubozu|vwap|rsi\b|\d+-dmas?\b|technical (?:view|pick)|price target|initiates|"
    r"should you (?:buy|subscribe|invest)|what'?s buzzing|preview\b|explained\b|how to\b|most active|horoscope|"
    r"asx\b|australian|can (?:the )?(?:index|nifty|sensex|market)"
)

INDEX = _rx(r"nifty|sensex|dalal street|indian (?:stock )?markets?|india vix")
UP_DOWN = (r"crash\w*|plung\w+|tank(?:s|ed)?\b|slump\w*|tumbl\w+|nosediv\w+|sink(?:s|ing)?\b|sank|soar\w*|surg\w+|"
           r"zoom\w*|skyrocket\w*|bloodbath|(?:lower|upper) circuit|circuit breaker|trading halt")
SHOCK = _rx(UP_DOWN)
MOVED = _rx(UP_DOWN + r"|jump\w*|fall(?:s|en|ing)?\b|fell|drop\w*|declin\w+|slid\w*|slip\w*|ris(?:e|es|ing)\b|rose|ralli\w+|rally\w*|gain\w*|climb\w*|hits?\b")
PERCENT = re.compile(r"(\d+(?:\.\d+)?)\s?(?:%|per ?cent)", re.IGNORECASE)
# A percentage over a longer stretch is history, not today's move.
LONG_SPAN = _rx(r"(?:in|over|since|from|this|last|past) (?:a |an |the |its |last |past |\d+[ -]?)*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|month|year|yr|quarter|listing|ipo|low|high|20\d\d)|yoy|qoq|52-week")
# Signs that a story carried by an Indian outlet is about somewhere else.
FOREIGN = _rx(r"nasdaq|wall street|dow jones|dow\b|s&p 500|nvidia|anthropic|openai|tesla|bitcoin|crypto\w*|us (?:stocks?|markets?)|jpmorgan|china|japan|europe\w*")
DOLLARS = re.compile(r"\$\s?\d")
INDIA = _rx(r"india\w*|nse\b|bse\b|nifty|sensex|rbi\b|sebi\b|crore|lakh|dalal|rs\.? ?\d|govt|delhi|mumbai")

# Percentages of these are not share price moves.
ACCOUNTS = _rx(r"profit|revenue|sales|stake|ebitda|margins?|income|premium|subscri\w+")

# (reason, pattern, needs an Indian company or India in the story)
HIGH = [
    ("RBI decision", _rx(r"(?:rbi|mpc|reserve bank of india)\b.{0,60}\b(?:hike|cut|rais|lower|hold|keep|unchanged|slash|decision|repo|crr|surprise)\w*"), False),
    ("Fed decision", _rx(r"(?:fed|fomc|federal reserve)\b.{0,40}\b(?:hikes|cuts|raises|lowers|holds|keeps|slashes|decision|leaves)\b"), False),
    ("Union Budget", _rx(r"(?:union |interim )budget|budget 20\d\d"), False),
    ("War or sanctions", _rx(r"(?:airstrikes?|air strikes?|missile|ceasefire|war (?:breaks|escalat)\w*|invasion|invades|sanctions? on india|border clash\w*)\b"), False),
    ("Trade tariffs on India", _rx(r"tariffs?\b.{0,40}\bindia|india\w*\b.{0,40}\btariffs?\b"), False),
    ("Fraud or default", _rx(r"fraud|scam\b|defaults? on|insolven\w+|bankrupt\w*|money laundering|accounting (?:lapse|irregularit)\w*|raids?\b|arrest\w*"), True),
    ("Regulator action", _rx(r"(?:sebi|rbi|usfda|us fda|cci|enforcement directorate)\b.{0,50}\b(?:bar|ban|penal|fine|probe|restrict|warn|order|cancel|suspend|show[- ]cause|import alert)\w*"), True),
    ("Takeover or merger", _rx(r"(?:to )?acquir(?:e|es|ed)\b|takeover|merg(?:er|es|ed)\b|demerg\w+|open offer|delist\w*|to buy (?:\w+ ){0,3}stake"), True),
    ("Top management exit", _rx(r"(?:ceo|cfo|md|managing director|chairman|chairperson|founder|promoter|top-level)\b.{0,40}\b(?:resign|quit|step|exit|oust|remov|sack)\w*|(?:resign|quit|exit)\w* .{0,30}\b(?:ceo|cfo|md|managing director)\b"), True),
]
MEDIUM = [
    ("Company results", _rx(r"q[1-4]\b|net profit|quarterly (?:results?|profit|loss)|(?:profit|revenue|sales|ebitda)\b.{0,30}\b(?:ris|fall|fell|jump|surg|declin|slump|grow|up|down)\w*"), True),
    ("Order or deal", _rx(r"(?:wins?|bags?|secures?|receives?|lands?|signs?)\b.{0,40}\b(?:orders?|contracts?|deals?|ppa|pact|project|mou|approval)\b"), True),
    ("Payout or share change", _rx(r"dividend|bonus (?:share |stock )?issue|bonus shares?|stock split|buy-?back|rights issue|qip\b"), True),
    ("Stake sale", _rx(r"block deal|bulk deal|(?:stake|share) (?:sale|sell)|sells? .{0,30}stake|offloads?|offer for sale|ofs\b"), True),
    ("IPO", _rx(r"ipo\b"), True),
    ("Rating change", _rx(r"(?:downgrad|upgrad)\w+"), True),
    ("Government policy", _rx(r"(?:govt|government|cabinet|centre|gst council|sebi|rbi)\b.{0,50}\b(?:approv|extend|impos|hike|cut|notif|clear|propos|plan|announc|allow|ban)\w*"), True),
    ("Growth, prices or jobs data", _rx(r"(?:india|us|china)\w*('s)?\b.{0,30}\b(?:gdp|inflation|cpi|wpi|pmi|iip|jobs data|payrolls)\b|(?:gdp|inflation|cpi|wpi|pmi|iip) (?:data|eases|rises|falls|cools|jumps|at)\b"), False),
    ("Foreign fund flows", _rx(r"(?:fiis?|fpis?|foreign (?:investors?|portfolio investors?|funds?))\b"), False),
    ("Rupee or crude oil", _rx(r"rupee|brent|crude (?:oil|prices?)|oil prices?|opec\b"), False),
    ("US rate outlook", _rx(r"(?:fed|fomc|federal reserve)\b.{0,40}\b(?:rate|outlook|minutes|expectation|powell)\w*"), False),
    ("Market move", _rx(r"(?:nifty|sensex)\b.{0,60}\b(?:settles?|ends?|closes?|falls?|rises?|gains?|drops?|slips?|jumps?|rall\w+|lower|higher)\b"), False),
]


def _company_names() -> re.Pattern:
    """Symbols (exact case, so 'oil' is not OIL) and company names. Shared first words alone name nobody."""
    symbols, names = set(), set()
    for symbol, full in NSE_STOCKS.items():
        if len(symbol) >= 3:
            symbols.add(symbol)
        words = re.sub(r"\(.*?\)|\bLtd\b\.?|\bLimited\b", "", full).split()
        names.update(ALIASES.get(symbol, ()))
        if len(words) >= 2:
            names.add(" ".join(words[:2]))
        if words and len(words[0]) >= 4 and words[0].lower() not in GENERIC:
            names.add(words[0])
    join = lambda items: "|".join(re.escape(i) for i in sorted(items, key=len, reverse=True) if i)
    return re.compile(rf"(?<!\w)(?:{join(symbols)}|{join(names)})(?!\w)")


COMPANIES = _company_names()


def _published(value: str) -> datetime | None:
    try:
        return datetime.strptime((value or "")[:16], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def classify(title: str, summary: str = "", published_at: str = "", now: datetime | None = None, indian_outlet: bool = False) -> dict:
    """Return {"level": "high" | "medium" | "low", "reason": str}. The reason is empty for low, except for old news."""
    title = " ".join((title or "").replace("\u2019", "'").split())
    low = {"level": "low", "reason": ""}
    when = _published(published_at)
    if when and (now or datetime.now(timezone.utc)) - when > timedelta(days=MAX_AGE_DAYS):
        return {"level": "low", "reason": "Old news"}
    if not title or NOISE.search(title):
        return low

    local = bool(INDIA.search(title) or COMPANIES.search(title) or INDIA.search((summary or "")[:300]))
    # An Indian outlet writes about small companies the stock list does not know.
    local = local or (indian_outlet and not FOREIGN.search(title) and not DOLLARS.search(title))
    level = reason = None
    if INDEX.search(title) and SHOCK.search(title):
        level, reason = "high", "Sharp market move"
    if level is None and local and not INDEX.search(title) and MOVED.search(title) and not LONG_SPAN.search(title) and not ACCOUNTS.search(title):
        biggest = max((float(p) for p in PERCENT.findall(title)), default=0)
        if biggest >= BIG_MOVE:
            level, reason = "high", "Big share price move"
        elif biggest >= MOVE:
            level, reason = "medium", "Share price move"
    if reason != "Sharp market move":  # a named cause says more than the size of the move
        for why, pattern, needs_local in HIGH:
            if pattern.search(title) and (local or not needs_local):
                level, reason = "high", why
                break
    if level is None:
        for why, pattern, needs_local in MEDIUM:
            if pattern.search(title) and (local or not needs_local):
                level, reason = "medium", why
                break
    if level is None:
        return low
    # Without a date it may be years old, so it can't claim the top level.
    if level == "high" and when is None:
        level = "medium"
    return {"level": level, "reason": reason}


def add_impact(articles: list[dict]) -> list[dict]:
    """The same articles, each with an "impact"."""
    return [{**a, "impact": classify(a.get("title", ""), a.get("summary", ""), a.get("published_at", ""), indian_outlet=a.get("source_type") == "rss")} for a in articles]
