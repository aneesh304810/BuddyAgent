"""Buddy Connect: every outside API Buddy uses, in one catalog, called one way.

The catalog (CATALOG) says for each service: where it lives (with backup hosts), how it signs in (a key in a
header, or a username and password exchanged for a token), which settings hold its secrets, what a call costs,
how often it may be called, whether it may ever see the owner's personal data, and a small health check.

call() does the rest the same way for every service: adds the key or token (minting and reusing tokens), tries
the backup host when one can't be reached, retries once on a server hiccup, keeps to the rate limit, refuses
personal data for services that may not see it, logs every call (time, cost, error) for Insights, remembers the
last result for the Connections status, and turns failures into ConnectError with the service's own reason.

Services are grouped by area (GROUPS: travel and transit, finance and markets, shopping, search, news and trends, weather,
AI models) for the app and for find. Adding an API later: one CATALOG entry with its group; then call(memory, "name", "/path", ...). Stage 1 moved NJ Transit, MTA,
PATH and Serper here; stage 2 markets, trends and news, flights and weather. The free AI models keep their own
failover and report each result; Claude and Plaid keep their own clients and are listed for the status.
"""

import base64
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone

from .tools import ToolError

log = logging.getLogger("buddy.connect")
UA = "Buddy/1.0 (personal assistant; read-only)"

# privacy: "public" services only ever get general requests (search words, a line name); "personal" ones may see
# the owner's data (and only with personal=True does a call say it carries any).
CATALOG: dict[str, dict] = {
    "serper": {"group": "Search", 
        "title": "Serper (Google search, news, places)", "hosts": ["https://google.serper.dev"],
        "auth": {"type": "header", "header": "X-API-KEY", "secret": "BUDDY_SERPER_KEY"},
        "cost": 0.001, "per_minute": 60, "privacy": "public", "used_for": "web, news and places search",
        "health": {"path": "/search", "json": {"q": "weather", "num": 1}}, "moved": True},
    # Buddy Search (buddysearch.py): more search providers, routed by what is asked; only the search words go out,
    # and for places an area name, never the owner's position.
    "brave": {"group": "Search", "title": "Brave Search (web and news)", "hosts": ["https://api.search.brave.com"],
              "auth": {"type": "header", "header": "X-Subscription-Token", "secret": "BUDDY_BRAVE_KEY"},
              "cost": 0.005, "per_minute": 50, "privacy": "public", "no_backup": True,
              "used_for": "web and news search for Buddy Search: an independent index (the search words only)",
              "health": {"path": "/res/v1/web/search?q=weather&count=1"}},
    "tavily": {"group": "Search", "title": "Tavily (research search)", "hosts": ["https://api.tavily.com"],
               "auth": {"type": "header", "header": "Authorization", "prefix": "Bearer ", "secret": "BUDDY_TAVILY_KEY"},
               "cost": 0.008, "per_minute": 40, "privacy": "public", "no_backup": True,
               "used_for": "research and web search for Buddy Search, made for AI agents (the search words only)",
               "health": {"path": "/search", "json": {"query": "weather", "max_results": 1}}},
    "nominatim": {"group": "Search", "title": "OpenStreetMap places (Nominatim)",
                  "hosts": ["https://nominatim.openstreetmap.org"], "auth": {"type": "none"}, "cost": 0.0,
                  "per_minute": 50, "privacy": "public", "no_backup": True,
                  "used_for": "finding an area or a place by name in OpenStreetMap's open data (the words and area "
                              "name only); at most one request a second and every answer cached, as its usage "
                              "policy asks"},
    "overpass": {"group": "Search", "title": "OpenStreetMap places by kind (Overpass)",
                 "hosts": ["https://overpass-api.de"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 10,
                 "privacy": "public", "no_backup": True,
                 "used_for": "places of a kind (restaurants, cafes, pharmacies...) inside an area, from OpenStreetMap"},
    "njt_rail": {"group": "Travel & transit", 
        "title": "NJ Transit trains (RailData)",
        "hosts": ["https://raildata.njtransit.com/api/TrainData", "https://raildata.njt.gov/api/TrainData"],
        "auth": {"type": "token", "login": "/getToken", "fields": {"username": "BUDDY_NJT_USERNAME",
                                                                   "password": "BUDDY_NJT_PASSWORD"},
                 "hours": 23, "memory_key": "transit:njt_token:rail"},
        "cost": 0.0, "per_minute": 30, "privacy": "public", "used_for": "NJ Transit train service messages",
        "health": {"login": True}, "moved": True},
    "njt_bus": {"group": "Travel & transit", 
        "title": "NJ Transit buses and light rail (GTFS-BUS)", "hosts": ["https://pcsdata.njtransit.com/api/GTFSG2"],
        "auth": {"type": "token", "login": "/authenticateUser",
                 "fields": {"username": "BUDDY_NJT_USERNAME", "password": "BUDDY_NJT_PASSWORD"},
                 "hours": 23, "memory_key": "transit:njt_token:gtfs_bus"},
        "cost": 0.0, "per_minute": 30, "privacy": "public", "used_for": "bus and light rail alerts",
        "health": {"login": True}, "moved": True},
    "mta": {"group": "Travel & transit", 
        "title": "MTA (subway, buses, LIRR, Metro-North)", "hosts": ["https://api-endpoint.mta.info"],
        "auth": {"type": "none"}, "cost": 0.0, "per_minute": 30, "privacy": "public",
        "used_for": "New York transit alerts",
        "health": {"path": "/Dataservice/mtagtfsfeeds/camsys%2Fall-alerts.json"}, "moved": True},
    "path": {"group": "Travel & transit", 
        "title": "PATH (Port Authority)", "hosts": ["https://www.panynj.gov"], "auth": {"type": "none"},
        "cost": 0.0, "per_minute": 30, "privacy": "public", "used_for": "PATH next trains and incidents",
        "health": {"path": "/bin/portauthority/ridepath.json"}, "moved": True},
    # Markets, trends and news (stage 2): the modules pass their own headers; Buddy Connect sends, logs, explains.
    "alpaca": {"group": "Finance & markets", "title": "Alpaca (market data)", "hosts": ["https://data.alpaca.markets"],
               "auth": {"type": "header", "header": "APCA-API-KEY-ID", "secret": "BUDDY_ALPACA_KEY_ID"},
               "cost": 0.0, "per_minute": 180, "privacy": "public", "used_for": "prices, news and trade ideas",
               "health": {"path": "/v2/stocks/snapshots?symbols=SPY", "headers_from": {
                   "APCA-API-KEY-ID": "BUDDY_ALPACA_KEY_ID", "APCA-API-SECRET-KEY": "BUDDY_ALPACA_SECRET"}},
               "moved": True},
    # Debt & Interest (debt.py) and Buddy's own card catalog (cardbook.py): the CFPB's public card-terms survey,
    # twice a year; nothing about the owner goes out.
    "cfpb": {"group": "Finance & markets", "title": "CFPB card-terms survey (public credit card offers)",
             "hosts": ["https://www.consumerfinance.gov", "https://files.consumerfinance.gov"],
             "auth": {"type": "none"}, "cost": 0.0, "per_minute": 6, "privacy": "public", "no_backup": True,
             "used_for": "the CFPB's Terms of Credit Card Plans survey (its page and data file only): the 0% offers "
                         "for your debt comparisons, and the list of US card plans in Buddy's own card catalog",
             "moved": True},
    # CardAPI (cardapi.py): the owner's own key; the whole catalog is downloaded, so nothing about the owner goes out.
    "cardapi": {"group": "Finance & markets", "title": "CardAPI (outside card catalog; off unless BUDDY_CARDAPI=on)",
                "hosts": ["https://api.cardapi.dev"],
                "auth": {"type": "header", "header": "Authorization", "prefix": "Bearer ", "secret": "BUDDY_CARDAPI_KEY"},
                "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
                "used_for": "not used while it is off (Buddy keeps its own card catalog). When on: the catalog of US "
                            "credit cards, downloaded whole: never the owner's cards, spending or balances",
                "health": {"path": "/v1/auth/usage"}, "moved": True},
    # Market school (market_school.py): free official data; only series names and tickers go out.
    "fred": {"group": "Finance & markets", "title": "FRED (rates and inflation)", "hosts": ["https://api.stlouisfed.org"],
             "auth": {"type": "param", "secret": "BUDDY_FRED_KEY"}, "cost": 0.0, "per_minute": 60, "privacy": "public",
             "no_backup": True, "used_for": "the Fed's rate, Treasury yields, inflation and jobs for Market school",
             "health": {"custom": "market_school.check_fred"}, "moved": True},
    "finnhub": {"group": "Finance & markets", "title": "Finnhub (news, earnings, insiders)",
                "hosts": ["https://finnhub.io"], "auth": {"type": "header", "header": "X-Finnhub-Token",
                                                           "secret": "BUDDY_FINNHUB_KEY"},
                "cost": 0.0, "per_minute": 50, "privacy": "public", "no_backup": True,
                "used_for": "headlines, earnings dates, insider buying and selling, analyst ratings and live "
                            "quotes for buy and sell signals (ticker symbols only)",
                "health": {"custom": "finnhub.check"}, "moved": True},
    "cftc": {"group": "Finance & markets", "title": "CFTC (who holds the futures)",
             "hosts": ["https://publicreporting.cftc.gov"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 30,
             "privacy": "public", "no_backup": True,
             "used_for": "the weekly Commitments of Traders report for 17 futures markets: how many contracts large "
                         "speculators, hedgers and small traders hold (market codes and a date only; public domain, "
                         "credited to the CFTC)",
             "terms": "US government work, public domain; the CFTC asks to be credited.",
             "health": {"custom": "cftc.check"}, "moved": True},
    "finra": {"group": "Finance & markets", "title": "FINRA (short selling)",
              "hosts": ["https://api.finra.org", "https://cdn.finra.org"], "auth": {"type": "none"}, "cost": 0.0,
              "per_minute": 30, "privacy": "public", "no_backup": True,
              "used_for": "short selling in your watchlist's US stocks: the daily short sale volume file (nothing "
                          "is sent but the date) and short interest twice a month (the watchlist's ticker symbols). "
                          "FINRA's terms: for your personal, non-commercial use only, so it is shown on the "
                          "Investments page by code and not given to an AI model or used in Buddy's learning",
              "terms": "Personal, non-commercial use only (FINRA's Equity Data terms); commercial use needs a FINRA "
                       "licence.",
              "health": {"custom": "finra.check"}, "moved": True},
    "bls": {"group": "Finance & markets", "title": "BLS (government price indexes)", "hosts": ["https://api.bls.gov"],
            "auth": {"type": "none"}, "cost": 0.0, "per_minute": 5, "privacy": "public", "no_backup": True,
            "used_for": "monthly consumer price indexes by category, for seasonal price patterns (no key needed)",
            "moved": True},
    "osv": {"group": "Security", "title": "OSV (open vulnerability database)", "hosts": ["https://api.osv.dev"],
            "auth": {"type": "none"}, "cost": 0.0, "per_minute": 120, "privacy": "public", "no_backup": True,
            "used_for": "published vulnerabilities for the exact package versions Buddy runs (names and versions only)",
            "moved": True},
    "cisa_kev": {"group": "Security", "title": "CISA Known Exploited Vulnerabilities", "hosts": ["https://www.cisa.gov"],
                 "auth": {"type": "none"}, "cost": 0.0, "per_minute": 6, "privacy": "public", "no_backup": True,
                 "used_for": "the US government's list of flaws being used in real attacks (nothing is sent)",
                 "moved": True},
    "epss": {"group": "Security", "title": "EPSS (exploit likelihood, FIRST.org)", "hosts": ["https://api.first.org"],
             "auth": {"type": "none"}, "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
             "used_for": "how likely a published vulnerability is to be exploited soon (CVE ids only)", "moved": True},
    "hibp": {"group": "Security", "title": "Have I Been Pwned (published breaches)",
             "hosts": ["https://haveibeenpwned.com"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 4,
             "privacy": "public", "no_backup": True, "moved": True,
             "used_for": "the public list of companies that reported a data breach (nothing is sent)"},
    # Buddy Intelligence Platform (bip_sources.py): free official sources, a technology's search phrase only.
    "europepmc": {"group": "Intelligence", "title": "Europe PMC (biomedical papers)", "hosts": ["https://www.ebi.ac.uk"],
                  "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public", "no_backup": True,
                  "used_for": "new biomedical research papers on a technology (the search phrase only)", "moved": True},
    "clinicaltrials": {"group": "Intelligence", "title": "ClinicalTrials.gov (registered studies)",
                       "hosts": ["https://clinicaltrials.gov"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60,
                       "privacy": "public", "no_backup": True,
                       "used_for": "registered clinical studies on a technology, with sponsor and phase", "moved": True},
    "usaspending": {"group": "Intelligence", "title": "USAspending.gov (federal contracts and grants)",
                    "hosts": ["https://api.usaspending.gov"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60,
                    "privacy": "public", "no_backup": True,
                    "used_for": "US federal awards that mention a technology, with recipient and amount", "moved": True},
    "gdelt": {"group": "Intelligence", "title": "GDELT (news worldwide)", "hosts": ["https://api.gdeltproject.org"],
              "auth": {"type": "none"}, "cost": 0.0, "per_minute": 40, "privacy": "public", "no_backup": True,
              "used_for": "news coverage of a technology: title, outlet and date (the search phrase only); also the "
                          "last one asked for news on a topic when Google News and the connected news services "
                          "cannot answer (the search words only); asked at most once every 5.5 seconds, as the "
                          "service requires", "moved": True},
    "openaccess": {"group": "Intelligence", "title": "Open-access papers (free full text)",
                   "hosts": ["https://arxiv.org"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 12,
                   "privacy": "public", "no_backup": True,
                   "used_for": "the research library: the free PDF of a paper whose licence lets it be kept (Creative "
                               "Commons, public domain, or an arXiv preprint for your own reading); nothing about "
                               "you is sent, and a site that asks to prove you're human is left alone",
                   "terms": "Only openly licensed copies OpenAlex lists, and arXiv's own PDFs (arXiv allows "
                            "downloads for personal reading; Buddy asks a few a minute). Never a paywall or SSRN.",
                   "moved": True},
    "openalex": {"group": "Intelligence", "title": "OpenAlex (scholarly works)", "hosts": ["https://api.openalex.org"],
                 "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public", "no_backup": True,
                 "used_for": "new scholarly works on a technology across every field", "moved": True},
    "nih_reporter": {"group": "Intelligence", "title": "NIH RePORTER (research grants)",
                     "hosts": ["https://api.reporter.nih.gov"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 30,
                     "privacy": "public", "no_backup": True, "used_for": "US health research grants on a technology",
                     "moved": True},
    "nsf": {"group": "Intelligence", "title": "NSF (research grants)",
            "hosts": ["https://api.nsf.gov", "https://www.research.gov"], "auth": {"type": "none"}, "cost": 0.0,
            "per_minute": 30, "privacy": "public", "used_for": "US science research grants on a technology",
            "moved": True},
    "sbir": {"group": "Intelligence", "title": "SBIR.gov (small-business grants)", "hosts": ["https://api.www.sbir.gov"],
             "auth": {"type": "none"}, "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
             "used_for": "US research grants to small companies working on a technology", "moved": True},
    "sec_search": {"group": "Intelligence", "title": "SEC EDGAR full-text search", "hosts": ["https://efts.sec.gov"],
                   "auth": {"type": "none"}, "cost": 0.0, "per_minute": 120, "privacy": "public", "no_backup": True,
                   "used_for": "company filings that mention a technology (sent with the contact email SEC asks for)",
                   "moved": True},
    "eia": {"group": "Finance & markets", "title": "EIA (oil and gas prices)", "hosts": ["https://api.eia.gov"],
            "auth": {"type": "param", "secret": "BUDDY_EIA_KEY"}, "cost": 0.0, "per_minute": 60, "privacy": "public",
            "no_backup": True, "used_for": "oil and natural gas prices for Market school",
            "health": {"custom": "market_school.check_eia"}, "moved": True},
    "sec": {"group": "Finance & markets", "title": "SEC EDGAR (company filings)",
            "hosts": ["https://data.sec.gov", "https://www.sec.gov"], "auth": {"type": "param", "secret": "BUDDY_SEC_CONTACT"},
            "cost": 0.0, "per_minute": 300, "privacy": "public", "no_backup": True,
            "used_for": "a company's yearly revenue, profit, cash and debt from its filings (SEC asks for a contact "
                        "email in each request: the one you set, nothing else)",
            "health": {"custom": "market_school.check_sec"}, "moved": True},
    "reddit": {"group": "News & trends", "title": "Reddit", "hosts": ["https://www.reddit.com", "https://oauth.reddit.com"],
               "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public",
               "used_for": "what people say about stocks and topics", "moved": True, "no_backup": True},
    "stocktwits": {"group": "Finance & markets", "title": "StockTwits", "hosts": ["https://api.stocktwits.com"], "auth": {"type": "none"},
                   "cost": 0.0, "per_minute": 60, "privacy": "public", "used_for": "trader sentiment", "moved": True},
    "yahoo": {"group": "Finance & markets", "title": "Yahoo Finance", "hosts": ["https://query1.finance.yahoo.com"], "auth": {"type": "none"},
              "cost": 0.0, "per_minute": 60, "privacy": "public", "used_for": "India market prices", "moved": True},
    "french_data": {"group": "Finance & markets", "title": "Kenneth French data library (factor returns)",
                    "hosts": ["https://mba.tuck.dartmouth.edu"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 10,
                    "privacy": "public", "no_backup": True,
                    "used_for": "monthly returns of the market, size, value and momentum, as a yardstick (file names only)"},
    "fund_holdings": {"group": "Finance & markets", "title": "Fund holdings files (stock lists)",
                      "hosts": ["https://www.ssga.com"], "auth": {"type": "none"}, "cost": 0.0, "per_minute": 6,
                      "privacy": "public", "no_backup": True,
                      "used_for": "what an index fund holds, as a dated list of stocks (off until you switch it on)"},
    "alphavantage": {"group": "Finance & markets", "title": "Alpha Vantage (news sentiment)",
                     "hosts": ["https://www.alphavantage.co"], "auth": {"type": "param", "secret": "BUDDY_ALPHAVANTAGE_KEY"},
                "health": {"path": "/query?function=GLOBAL_QUOTE&symbol=IBM", "key_param": "apikey", "expect": "Global Quote"},
                     "cost": 0.0, "per_minute": 5, "privacy": "public", "no_backup": True,
                     "used_for": "how the news on a company reads, as a score (ticker symbols only)"},
    "marketaux": {"group": "Finance & markets", "title": "Marketaux (news sentiment and news search)",
                  "hosts": ["https://api.marketaux.com"], "auth": {"type": "param", "secret": "BUDDY_MARKETAUX_KEY"},
                "health": {"path": "/v1/news/all?limit=1&language=en", "key_param": "api_token", "expect": "data"},
                  "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                  "used_for": "how the news on a company reads, as a score (ticker symbols only); also news on a "
                              "topic when Google News (Serper) cannot answer (the search words only), asked fourth"},
    "newsdata": {"group": "Finance & markets", "title": "NewsData.io (news search and fact check)",
                 "hosts": ["https://newsdata.io"], "auth": {"type": "param", "secret": "BUDDY_NEWSDATA_KEY"},
                "health": {"path": "/api/1/latest?q=news&language=en", "key_param": "apikey", "expect": "results"},
                 "cost": 0.0, "per_minute": 5, "privacy": "public", "no_backup": True,
                 "used_for": "news on a topic when Google News (Serper) cannot answer (the search words only), "
                             "asked second; and who else reports a story Buddy is unsure of (a company's name "
                             "and a few headline words), asked first of three"},
    "perigon": {"group": "Finance & markets", "title": "Perigon (news search and fact check)",
                "hosts": ["https://api.goperigon.com", "https://api.perigon.io"],
                "auth": {"type": "header", "header": "x-api-key", "secret": "BUDDY_PERIGON_KEY"},
                "health": {"path": "/v1/all?q=news&size=1"},
                "cost": 0.0, "per_minute": 5, "privacy": "public",
                "used_for": "news on a topic when Google News (Serper) cannot answer (the search words only), "
                            "asked third; and who else reports a story Buddy is unsure of (a company's name and "
                            "a few headline words), asked second of three"},
    "newscatcher": {"group": "Finance & markets", "title": "NewsCatcher (news search and fact check)",
                    # The News API (not the older v3 one, which takes x-api-token at v3-api.newscatcherapi.com)
                    "hosts": ["https://api.newscatcherapi.com"],
                    "auth": {"type": "header", "header": "x-api-key", "secret": "BUDDY_NEWSCATCHER_KEY"},
                    "health": {"path": "/news-api/search?q=news&limit=1&search_window=7d"},
                    "cost": 0.0, "per_minute": 5, "privacy": "public", "no_backup": True,
                    "used_for": "news on a topic when Google News (Serper) cannot answer (the search words only), "
                                "asked first; and who else reports a story Buddy is unsure of (a company's name "
                                "and a few headline words), asked last of three"},
    "tiingo": {"group": "Finance & markets", "title": "Tiingo (price cross-check)", "hosts": ["https://api.tiingo.com"],
               "auth": {"type": "header", "header": "Authorization", "prefix": "Token ", "secret": "BUDDY_TIINGO_KEY"},
               "health": {"path": "/api/test"},
               "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
               "used_for": "a second source to check the kept daily prices against (ticker symbols and dates only)"},
    "stooq": {"group": "Finance & markets", "title": "Stooq", "hosts": ["https://stooq.com"], "auth": {"type": "none"}, "cost": 0.0,
              "per_minute": 60, "privacy": "public", "used_for": "backup price history", "moved": True},
    "coinbase": {"group": "Finance & markets", "title": "Coinbase (crypto prices)", "hosts": ["https://api.exchange.coinbase.com"],
                 "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public",
                 "used_for": "crypto prices", "moved": True},
    "github": {"group": "News & trends", "title": "GitHub (trending projects)", "hosts": ["https://api.github.com"], "auth": {"type": "none"},
               "cost": 0.0, "per_minute": 30, "privacy": "public", "used_for": "new projects on watched topics",
               "moved": True},
    "hackernews": {"group": "News & trends", "title": "Hacker News", "hosts": ["https://hn.algolia.com"], "auth": {"type": "none"},
                   "cost": 0.0, "per_minute": 60, "privacy": "public", "used_for": "tech discussions", "moved": True},
    "arxiv": {"group": "News & trends", "title": "arXiv (papers)", "hosts": ["https://export.arxiv.org"], "auth": {"type": "none"},
              "cost": 0.0, "per_minute": 40, "privacy": "public", "used_for": "new research papers", "moved": True},
    "serpapi": {"group": "News & trends", "title": "SerpApi (Google Trends)", "hosts": ["https://serpapi.com"],
                "auth": {"type": "param", "secret": "BUDDY_SERPAPI_KEY"},
                "health": {"path": "/account.json", "key_param": "api_key", "refused": "error"}, "cost": 0.01, "per_minute": 30,
                "privacy": "public", "used_for": "rising searches", "moved": True},
    "airlabs": {"group": "Travel & transit", "title": "AirLabs (flights)", "hosts": ["https://airlabs.co"],
                "auth": {"type": "param", "secret": "BUDDY_AIRLABS_KEY"},
                "health": {"path": "/api/v9/ping", "key_param": "api_key", "refused": "error"}, "cost": 0.0, "per_minute": 30,
                "privacy": "public", "used_for": "flight status", "moved": True},
    # Award flights (awards.py): the owner's own Pro key, personal use; only the two airports and the dates go out.
    "seatsaero": {"group": "Travel & transit", "title": "Seats.aero (award flights)", "hosts": ["https://seats.aero"],
                  "auth": {"type": "header", "header": "Partner-Authorization", "prefix": "", "secret": "BUDDY_SEATSAERO_KEY"},
                  "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                  "health": {"custom": "awards.health"},
                  "used_for": "seats bookable with miles for a trip you ask about: the two airports and the dates, "
                              "never your points, cards or name"},
    "openmeteo": {"group": "Weather", "title": "Open-Meteo (weather)",
                  "hosts": ["https://api.open-meteo.com", "https://geocoding-api.open-meteo.com"],
                  "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public",
                  "used_for": "forecasts", "moved": True, "no_backup": True,
                  "health": {"path": "/v1/forecast?latitude=40.7&longitude=-74.0&current=temperature_2m"}},
    # Shopping: Amazon prices without scraping Amazon (amazon.py).
    # Daily deals collector (dealcollector.py): public deal feeds read a few times a day after their robots rules, and
    # official store APIs for the prices of what the owner wants; only feed addresses and product names go out.
    "slickdeals": {"group": "Shopping", "title": "Slickdeals (deal feeds)", "hosts": ["https://slickdeals.net"],
                   "auth": {"type": "none"}, "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                   "used_for": "the front page and popular deals, read a few times a day", "moved": True},
    "dealnews": {"group": "Shopping", "title": "DealNews (deal feed)", "hosts": ["https://www.dealnews.com"],
                 "auth": {"type": "none"}, "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                 "used_for": "editor-checked deals, read a few times a day", "moved": True},
    "deal_feed": {"group": "Shopping", "title": "Other deal feeds you added", "hosts": [], "auth": {"type": "none"},
                  "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                  "used_for": "deal sites' RSS feeds you added, read a few times a day", "moved": True},
    "deals_inbox": {"group": "Shopping", "title": "Deals inbox (deal emails and newsletters)", "hosts": [],
                    "auth": {"type": "basic", "fields": {"user": "BUDDY_DEALS_EMAIL_ADDRESS",
                                                         "password": "BUDDY_DEALS_EMAIL_APP_PASSWORD"}},
                    "cost": 0.0, "per_minute": 10, "privacy": "personal", "no_backup": True,
                    "used_for": "deal alerts and store, airline and hotel newsletters in a separate inbox, read each "
                                "night by code into the price book",
                    "health": {"custom": "dealmail.check"}, "moved": True},
    "bestbuy": {"group": "Shopping", "title": "Best Buy Products API", "hosts": ["https://api.bestbuy.com"],
                "auth": {"type": "param", "secret": "BUDDY_BESTBUY_KEY"}, "cost": 0.0, "per_minute": 5,
                "privacy": "public", "no_backup": True,
                "used_for": "Best Buy's price, regular price and sales for things you want",
                "health": {"custom": "dealcollector.check_bestbuy"}, "moved": True},
    "ebay": {"group": "Shopping", "title": "eBay Browse API", "hosts": ["https://api.ebay.com"],
             "auth": {"type": "basic", "fields": {"user": "BUDDY_EBAY_CLIENT_ID", "password": "BUDDY_EBAY_CLIENT_SECRET"}},
             "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
             "used_for": "new-item prices on eBay for things you want",
             "health": {"custom": "dealcollector.check_ebay"}, "moved": True},
    "serper_shopping": {"group": "Shopping", "title": "Google Shopping (via Serper)",
                        "hosts": ["https://google.serper.dev"],
                        "auth": {"type": "header", "header": "X-API-KEY", "secret": "BUDDY_SERPER_KEY"},
                        "cost": 0.001, "per_minute": 60, "privacy": "public",
                        "used_for": "Amazon and store prices for price watches",
                        "health": {"path": "/shopping", "json": {"q": "usb c cable", "num": 1}}, "moved": True},
    "keepa": {"group": "Shopping", "title": "Keepa (Amazon price history)", "hosts": ["https://api.keepa.com"],
              "auth": {"type": "param", "secret": "BUDDY_KEEPA_KEY"},
                "health": {"path": "/token", "key_param": "key", "expect": "tokensLeft"}, "cost": 0.0, "per_minute": 20,
              "privacy": "public", "used_for": "Amazon's exact price and 90-day average (optional, paid plan)",
              "moved": True},
    # Health (health_data.py): the phone's own data stays on this server; the public ones get only a drug,
    # topic or product name.
    "health_connect": {"group": "Health", "title": "Phone health data (Health Connect)", "auth": {"type": "phone"},
                       "privacy": "personal",
                       "used_for": "your steps, sleep, heart rate, workouts, HRV, blood oxygen, weight, body fat, "
                                   "blood pressure, glucose, breathing rate and VO2 max, from the phone: whatever "
                                   "Garmin Connect, Fitbit (and Pixel Watch), Samsung Health or other apps wrote "
                                   "to Health Connect",
                       "terms": "Your own data, sent by your phone with your permission. Google's Health Connect "
                                "rules: used only for Buddy's health features, never sold or used for ads.",
                       "reports": True},
    # The owner's Oura Ring (oura.py): read only, linked with Oura's sign-in coming back to this server's own page;
    # its refresh tokens work once, so oura.py renews them itself and keeps the newest (in the database).
    "oura": {"group": "Health", "title": "Oura Ring", "hosts": ["https://api.ouraring.com"],
             "auth": {"type": "oauth", "token_url": "https://api.ouraring.com/oauth/token",
                      "fields": {"client_id": "BUDDY_OURA_CLIENT_ID", "client_secret": "BUDDY_OURA_CLIENT_SECRET"}},
             "link": "oura",  # each user connects in the app (Connect): oura.start_link / finish_link / linked
             "cost": 0.0, "per_minute": 30, "privacy": "personal", "no_backup": True,
             "used_for": "your readiness, sleep, HRV, temperature, activity and workouts from the ring, for your "
                         "health plan",
             "terms": "Your own data, read with the access you granted in Oura's sign-in; kept on your server only.",
             "setup_command": "sudo bash /opt/buddy/deploy/oura.sh", "health": {"custom": "oura.check"},
             "moved": True},
    # The owner's WHOOP band (whoop.py): WHOOP's developer API v2, read only, linked like the Oura Ring.
    "whoop": {"group": "Health", "title": "WHOOP", "hosts": ["https://api.prod.whoop.com"],
              "auth": {"type": "oauth", "token_url": "https://api.prod.whoop.com/oauth/oauth2/token",
                       "fields": {"client_id": "BUDDY_WHOOP_CLIENT_ID", "client_secret": "BUDDY_WHOOP_CLIENT_SECRET"}},
              "link": "whoop", "cost": 0.0, "per_minute": 60, "privacy": "personal", "no_backup": True,
              "used_for": "your recovery, strain, sleep, HRV and workouts from the band, for your health plan; never "
                          "given to an AI model",
              "terms": "Your own data, read with the access you granted in WHOOP's sign-in; kept on your server only.",
              "setup_command": "sudo bash /opt/buddy/deploy/whoop.sh", "health": {"custom": "whoop.check"},
              "moved": True},
    # The owner's patient portals (fhirlabs.py): SMART on FHIR, read only; each health system's own address, signed
    # in at that system with a one-time state and PKCE; the app's client ID comes from fhir.epic.com.
    "mychart": {"group": "Health", "title": "MyChart (patient portals)", "hosts": ["https://open.epic.com"],
                "auth": {"type": "oauth", "fields": {"client_id": "BUDDY_EPIC_CLIENT_ID"}},
                "link": "fhirlabs", "cost": 0.0, "per_minute": 60, "privacy": "personal", "no_backup": True,
                "used_for": "your lab results from your health systems' patient portals (MyChart), read only, for "
                            "the Labs tab; never given to an AI model",
                "terms": "Your own records, read with the access you grant at your health system's sign-in.",
                "setup_command": "sudo bash /opt/buddy/deploy/set.sh BUDDY_EPIC_CLIENT_ID",
                "health": {"custom": "fhirlabs.check"}, "moved": True},
    # Restaurants (dining.py): Google's official Places API, for finding a table; only the search words and a
    # neighbourhood go out, never the owner's position. Without it, dining falls back to Serper's Maps results.
    "google_places": {"group": "Food & dining", "title": "Google Places (restaurants)",
                      "hosts": ["https://places.googleapis.com"],
                      "auth": {"type": "header", "header": "X-Goog-Api-Key", "secret": "BUDDY_GOOGLE_PLACES_KEY"},
                      "cost": 0.035, "per_minute": 30, "privacy": "public", "no_backup": True,
                      "used_for": "restaurants near you: ratings, prices, hours, phone, whether they take bookings",
                      "health": {"custom": "dining.check"}, "moved": True},
    # Trips (placereviews.py): reviews of the places on a trip and travel times, each through its official API.
    # Only public place names, cities and the places' own locations go out; the stay's location, rounded to about
    # 100 m, goes to Google's Routes API for the time it takes to get somewhere (never the phone's position).
    "tripadvisor": {"group": "Food & dining", "title": "Tripadvisor (reviews)",
                    "hosts": ["https://api.content.tripadvisor.com"],
                    "auth": {"type": "param", "secret": "BUDDY_TRIPADVISOR_KEY"}, "cost": 0.0, "per_minute": 30,
                    "privacy": "public", "no_backup": True,
                    "used_for": "on trips: restaurants' and sights' Tripadvisor rating, review count and ranking",
                    "terms": "Tripadvisor's Content API terms: shown with Tripadvisor's name and a link; kept a day.",
                    "setup_command": "sudo bash /opt/buddy/deploy/set.sh BUDDY_TRIPADVISOR_KEY",
                    "health": {"custom": "placereviews.check_tripadvisor"}, "moved": True},
    "yelp": {"group": "Food & dining", "title": "Yelp (reviews)", "hosts": ["https://api.yelp.com"],
             "auth": {"type": "header", "header": "Authorization", "prefix": "Bearer ", "secret": "BUDDY_YELP_KEY"},
             "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
             "used_for": "on trips: restaurants' Yelp rating and review count (best in the US and Canada)",
             "terms": "Yelp Fusion terms: shown with Yelp's name and a link; kept a day.",
             "setup_command": "sudo bash /opt/buddy/deploy/set.sh BUDDY_YELP_KEY",
             "health": {"custom": "placereviews.check_yelp"}, "moved": True},
    "google_routes": {"group": "Travel & transit", "title": "Google Routes (travel times)",
                      "hosts": ["https://routes.googleapis.com"],
                      "auth": {"type": "header", "header": "X-Goog-Api-Key", "secret": "BUDDY_GOOGLE_PLACES_KEY"},
                      "cost": 0.005, "per_minute": 30, "privacy": "personal", "no_backup": True,
                      "used_for": "on trips: how long it takes from where you stay to each sight, with traffic, for "
                                  "the time to leave (the same Google key as Places, with the Routes API enabled)",
                      "health": {"custom": "placereviews.check_routes"}, "moved": True},
    # Entertainment (events.py): Ticketmaster's Discovery API finds concerts, sports and shows with their ticket
    # pages; only the search words and a city go out. Movies (AMC, Regal, Fandango) have no public API: links only.
    "ticketmaster": {"group": "Entertainment", "title": "Ticketmaster (events)",
                     "hosts": ["https://app.ticketmaster.com"], "auth": {"type": "param", "secret": "BUDDY_TICKETMASTER_KEY"},
                     "cost": 0.0, "per_minute": 30, "privacy": "public", "no_backup": True,
                     "used_for": "concerts, sports and shows near you, with their ticket pages",
                     "health": {"custom": "events.check"}, "moved": True},
    "phone_contacts": {"group": "Calls", "title": "Phone contacts (who's calling)", "auth": {"type": "phone"},
                       "privacy": "personal", "used_for": "names and numbers from your phone, so Buddy greets callers "
                       "by name; kept only on your server", "reports": True},
    "openfda": {"group": "Health", "title": "openFDA (medicines)", "hosts": ["https://api.fda.gov"],
                "auth": {"type": "none"}, "cost": 0.0, "per_minute": 40, "privacy": "public",
                "used_for": "what a medicine is for, warnings, interactions, recalls",
                "terms": "Public domain (US government data); it must not be presented as endorsed by the FDA.",
                "health": {"path": "/drug/label.json?search=openfda.generic_name:ibuprofen&limit=1"}, "moved": True},
    "medlineplus": {"group": "Health", "title": "MedlinePlus (NIH health topics)",
                    "hosts": ["https://wsearch.nlm.nih.gov"], "auth": {"type": "none"}, "cost": 0.0,
                    "per_minute": 40, "privacy": "public", "used_for": "conditions and lab tests explained",
                    "health": {"path": "/ws/query?db=healthTopics&term=sleep&retmax=1", "raw": True},
                    "moved": True},
    "openfoodfacts": {"group": "Health", "title": "Open Food Facts (nutrition)",
                      "hosts": ["https://world.openfoodfacts.org"], "auth": {"type": "none"}, "cost": 0.0,
                      "per_minute": 30, "privacy": "public", "used_for": "nutrition and allergens of food products",
                      "terms": "Open Database License (ODbL): free to use with credit to Open Food Facts.",
                      "health": {"path": "/api/v2/product/3017624010701.json"}, "moved": True},
    # Food and supplement facts (foodfacts.py): looked up on the Health page; only the words typed go out.
    "usda_fdc": {"group": "Health", "title": "USDA FoodData Central (food facts)", "hosts": ["https://api.nal.usda.gov"],
                 "auth": {"type": "header", "header": "X-Api-Key", "secret": "BUDDY_USDA_KEY"}, "cost": 0.0,
                 "per_minute": 15, "privacy": "public", "no_backup": True,
                 "used_for": "calories, protein and other nutrients of the foods you look up on the Health page "
                             "(only the words you type are sent)",
                 "terms": "Public domain (CC0), from the US Department of Agriculture; the key is a free api.data.gov "
                          "key.",
                 "health": {"custom": "foodfacts.check"}, "moved": True},
    "pubmed": {"group": "Health", "title": "PubMed (research digest)", "hosts": ["https://eutils.ncbi.nlm.nih.gov"],
               "auth": {"type": "none"}, "cost": 0.0, "per_minute": 60, "privacy": "public", "no_backup": True,
               "used_for": "new studies on the health topics you choose, once a week, strongest evidence first "
                           "(only the topic words are sent, with tool=buddy and no email)",
               "terms": "NLM's E-utilities: free, at most 3 requests a second without a key. PubMed records are free "
                        "to use; abstracts may be copyrighted by their publishers.",
               "health": {"path": "/entrez/eutils/einfo.fcgi?db=pubmed&retmode=json&tool=buddy"}, "moved": True},
    # The freshness watch (freshness.py): official sources that say when a health rule may be out of date.
    "uspstf_api": {"group": "Health", "title": "US Preventive Services Task Force (Prevention TaskForce API)",
                   "hosts": ["https://epssdata.ahrq.gov"], "auth": {"type": "param", "secret": "BUDDY_USPSTF_KEY"},
                   "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
                   "used_for": "once a week, the task force's whole recommendation data set (nothing about you is "
                               "sent), to see whether a screening Buddy uses has changed, and its exact words",
                   "terms": "AHRQ grants the key on request (prior approval). The task force's text is shown "
                            "verbatim and cited, as its terms require. If AHRQ gives another address, set "
                            "BUDDY_USPSTF_URL.",
                   "health": {"custom": "freshness.check"}, "moved": True},
    "nhanes": {"group": "Health", "title": "CDC NHANES data files", "hosts": ["https://wwwn.cdc.gov"],
               "auth": {"type": "none"}, "cost": 0.0, "per_minute": 10, "privacy": "public", "no_backup": True,
               "used_for": "once a week, whether the next survey cycle's files are out (one file's address is "
                           "asked; nothing about you is sent)",
               "terms": "Public domain (CDC/NCHS).",
               "health": {"path": "/Nchs/Data/Nhanes/Public/2021/DataFiles/GLU_L.xpt", "raw": True}, "moved": True},
    "nih_dsld": {"group": "Health", "title": "NIH supplement labels (DSLD)", "hosts": ["https://api.ods.od.nih.gov"],
                 "auth": {"type": "none"}, "cost": 0.0, "per_minute": 20, "privacy": "public", "no_backup": True,
                 "used_for": "what a supplement's label says, ingredient by ingredient, for the products you look "
                             "up on the Health page (only the words you type are sent)",
                 "terms": "US government data from the NIH Office of Dietary Supplements, free to use.",
                 "health": {"path": "/dsld/v9/search-filter?q=vitamin%20d&size=1"}, "moved": True},
    # Home (nest.py): the owner's own thermostat, through Google's Smart Device Management API. Personal: commands
    # and readings about the owner's home, between Buddy and Google (which already holds them).
    "nest": {"group": "Home", "title": "Google Nest (thermostat)",
             "hosts": ["https://smartdevicemanagement.googleapis.com"],
             "auth": {"type": "oauth", "token_url": "https://oauth2.googleapis.com/token",
                      "fields": {"client_id": "BUDDY_NEST_CLIENT_ID", "client_secret": "BUDDY_NEST_CLIENT_SECRET",
                                 "refresh_token": "BUDDY_NEST_REFRESH_TOKEN", "project": "BUDDY_NEST_PROJECT_ID"}},
             "cost": 0.0, "per_minute": 10, "privacy": "personal",
             "used_for": "your thermostat: temperature, humidity, mode; changes only after your yes",
             "setup_command": "sudo bash /opt/buddy/deploy/nest.sh", "health": {"custom": "nest.devices"},
             "moved": True},
    # The free AI models keep their own failover (rests, model swaps) and report each result here.
    "openai": {"group": "AI models", "title": "OpenAI (paid AI, Intelligence Platform only)",
               "hosts": ["https://api.openai.com"],
               "auth": {"type": "header", "secret": "BUDDY_OPENAI_KEY", "prefix": "Bearer "},
               "health": {"path": "/v1/models"}, "per_minute": 60,
               "privacy": "public", "no_backup": True,
               "used_for": "optional: public records only (headlines, titles), for the Intelligence Platform's jobs "
                           "the owner assigns to it; never anything about the owner", "moved": True},
    "groq": {"group": "AI models", "title": "Groq (free AI)", "auth": {"type": "header", "secret": "BUDDY_GROQ_KEY"},
             "privacy": "public", "used_for": "free models for general work", "reports": True},
    "cerebras": {"group": "AI models", "title": "Cerebras (free AI)", "auth": {"type": "header", "secret": "BUDDY_CEREBRAS_KEY"},
                 "privacy": "public", "used_for": "free models for general work", "reports": True},
    "gemini": {"group": "AI models", "title": "Gemini (free AI)", "auth": {"type": "header", "secret": "BUDDY_GEMINI_KEY"},
               "privacy": "public", "used_for": "free models for general work", "reports": True},
    "added_ai": {"group": "AI models", "title": "AI providers you added", "auth": {"type": "none"}, "per_minute": 60,
                 "privacy": "public",
                 "used_for": "providers added in Buddy Maestro, for the jobs you assign to them; public work only, "
                             "never anything about the owner", "moved": True},
    "nvidia": {"group": "AI models", "title": "NVIDIA (free AI)", "auth": {"type": "header", "secret": "BUDDY_NVIDIA_KEY"},
               "privacy": "public", "used_for": "free models for general work", "reports": True},
    "openrouter": {"group": "AI models", "title": "OpenRouter (free AI)", "auth": {"type": "header", "secret": "BUDDY_OPENROUTER_KEY"},
                   "privacy": "public", "used_for": "free models for general work", "reports": True},
    "mistral": {"group": "AI models", "title": "Mistral (free AI)", "auth": {"type": "header", "secret": "BUDDY_MISTRAL_KEY"},
                "privacy": "public", "used_for": "free models for general work", "reports": True},
    "github_models": {"group": "AI models", "title": "GitHub Models (free AI)", "auth": {"type": "header",
                                                                   "secret": "BUDDY_GITHUB_MODELS_KEY"},
                      "privacy": "public", "used_for": "free models for general work", "reports": True,
                      "retired": "Not used any more: it kept hitting its limit. The key can be removed: "
                                 "sudo bash /opt/buddy/deploy/set.sh BUDDY_GITHUB_MODELS_KEY and press Enter."},
    # Listed for the status; they keep their own clients.
    "claude": {"group": "AI models", "title": "Claude (Anthropic)", "auth": {"type": "header", "secret": "ANTHROPIC_API_KEY"},
               "privacy": "personal", "used_for": "Buddy's thinking: everything personal goes only here"},
    # Phone calls (calls.py): Plivo places them; Deepgram hears and ElevenLabs speaks over Pipecat's live audio
    # links, which report how each call went here.
    "plivo": {"group": "Calls", "title": "Plivo (phone calls)", "hosts": ["https://api.plivo.com"],
              "auth": {"type": "basic", "fields": {"user": "BUDDY_PLIVO_AUTH_ID", "password": "BUDDY_PLIVO_AUTH_TOKEN",
                                                  "number": "BUDDY_PLIVO_NUMBER"}},
              "cost": 0.0, "per_minute": 60, "privacy": "personal", "no_backup": True,
              "used_for": "phone calls for you (appointments, questions, hold-and-connect); each one after your yes",
              "setup_command": "sudo bash /opt/buddy/deploy/calls.sh", "health": {"custom": "calls.plivo_health"}},
    "deepgram": {"group": "Calls", "title": "Deepgram (hears calls and Talk mode)", "hosts": ["https://api.deepgram.com"],
                 "auth": {"type": "header", "secret": "BUDDY_DEEPGRAM_KEY", "prefix": "Token "},
                 "cost": 0.0, "per_minute": 30, "privacy": "personal", "reports": True,
                 "used_for": "turns the other side's words into text on Buddy's calls, and yours in Talk mode as you "
                             "speak (live hearing); only while someone talks, and never kept by Deepgram to train on",
                 "setup_command": "sudo bash /opt/buddy/deploy/calls.sh", "health": {"path": "/v1/projects"}},
    "elevenlabs": {"group": "Calls", "title": "ElevenLabs (Buddy's call voice)", "hosts": ["https://api.elevenlabs.io"],
                   "auth": {"type": "header", "header": "xi-api-key", "secret": "BUDDY_ELEVENLABS_KEY"},
                   "cost": 0.0, "per_minute": 90, "privacy": "personal", "reports": True,
                   "used_for": "the natural voice Buddy speaks with on calls, and in the app when you choose it",
                   "setup_command": "sudo bash /opt/buddy/deploy/calls.sh", "health": {"custom": "calls.voice_health"}},
    "plaid": {"group": "Finance & markets", "title": "Plaid (banks)", "auth": {"type": "header", "secret": "BUDDY_PLAID_CLIENT_ID"},
              "privacy": "personal", "used_for": "bank and card transactions (read-only)"},
}


GROUPS = ["Travel & transit", "Finance & markets", "Shopping", "Food & dining", "Entertainment", "Health", "Home", "Calls", "Search", "News & trends",
          "Weather", "Security", "Intelligence", "AI models"]  # app order


def group_of(name: str) -> str:
    return CATALOG[name].get("group") or "Other"


class ConnectError(ToolError):
    """A call that failed: the service, the HTTP status (0 when it couldn't be reached) and its own reason."""

    def __init__(self, provider: str, message: str, status: int = 0, reason: str = ""):
        super().__init__(message)
        self.provider, self.status, self.reason = provider, status, reason
        self.code = status  # like urllib's HTTPError, for callers that check e.code


def _transport(url: str, data: bytes | None = None, headers: dict | None = None, method: str | None = None,
               timeout: int = 30) -> bytes:
    from .tools import require_https  # noqa: PLC0415
    req = urllib.request.Request(require_https(url), data=data, headers={"User-Agent": UA, **(headers or {})},
                                 method=method or None)
    with urllib.request.urlopen(req, timeout=timeout) as r:  # https only  # nosec B310
        body = r.read(20_000_000)
    if body[:2] == b"\x1f\x8b":  # sent zipped though nobody asked (Keepa does): read as what it is
        import gzip  # noqa: PLC0415
        body = gzip.decompress(body)
    return body


def multipart(fields: dict) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    body = b"".join(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
                    for k, v in fields.items()) + f"--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def name_for(url: str) -> str:
    """The catalog service a full address belongs to."""
    for name, entry in CATALOG.items():
        if any(url.startswith(h) for h in entry.get("hosts") or []):
            return name
    host = urllib.parse.urlparse(url).netloc
    for name, entry in CATALOG.items():
        if any(urllib.parse.urlparse(h).netloc == host for h in entry.get("hosts") or []):
            return name
    raise ConnectError(host, f"{host} isn't in Buddy Connect's catalog.")


def _secret(env, name: str) -> str:
    return ((env if env is not None else os.environ).get(name) or "").strip()


def _secret_names(name: str) -> list[str]:
    auth = CATALOG[name].get("auth") or {}
    if auth.get("type") in ("token", "oauth", "basic"):
        return list(auth["fields"].values())
    return [auth["secret"]] if auth.get("secret") else []


def missing_keys(name: str, env=None) -> list[str]:
    """The settings still empty for a service that has some of its secrets but not all (half set up): those need
    the owner. A service with none of its secrets is simply not set up, and gives []."""
    names = _secret_names(name)
    empty = [n for n in names if not _secret(env, n)]
    return empty if 0 < len(empty) < len(names) else []


def configured(name: str, env=None) -> bool:
    auth = CATALOG[name].get("auth") or {}
    if auth.get("type") in ("token", "oauth", "basic"):
        return all(_secret(env, s) for s in auth["fields"].values())
    return not auth.get("secret") or bool(_secret(env, auth["secret"]))


_lock = threading.Lock()
_recent: dict[str, list[float]] = {}


OFF_PREFIX = "connect:off:"
ALWAYS_ON = {"claude": "Claude is Buddy's own thinking: without it Buddy can't answer. To cut it off, stop Buddy.",
             "health_connect": "This is data your phone sends in; turn it off in the Buddy app's settings.",
             "phone_contacts": "This is data your phone sends in; turn it off in the Buddy app's settings."}


def is_off(memory, name: str) -> bool:
    """Whether the owner disconnected this service (the Security page). Its key stays; nothing is sent to it."""
    try:
        return memory is not None and bool(memory.get(OFF_PREFIX + name))
    except Exception:
        return False


def set_off(memory, name: str, off: bool, why: str = "") -> str:
    entry = CATALOG.get(name)
    if entry is None:
        raise ToolError(f"There is no service called {name}.")
    if name in ALWAYS_ON and off:
        raise ToolError(ALWAYS_ON[name])
    memory.set(OFF_PREFIX + name, json.dumps({"at": datetime.now(timezone.utc).isoformat(), "why": why[:200]}) if off else "")
    return (f"{entry['title']} is disconnected: Buddy sends it nothing until you reconnect it. Its key is still "
            "stored; rotate or remove the key if the service was breached." if off else
            f"{entry['title']} is connected again.")


def _rate_ok(name: str) -> bool:
    limit = CATALOG[name].get("per_minute")
    if not limit:
        return True
    now = time.monotonic()
    with _lock:
        calls = [t for t in _recent.get(name, []) if now - t < 60]
        if len(calls) >= limit:
            _recent[name] = calls
            return False
        calls.append(now)
        _recent[name] = calls
    return True


def _note(memory, name: str, ok: bool, endpoint: str, seconds: float, error: str = "", purpose: str = "") -> None:
    if memory is None:
        return
    from .travel import log_call  # noqa: PLC0415  (the api_calls table Insights reads)
    _table(memory)
    log_call(memory, name, endpoint, ok, seconds, purpose or "connect", error[:200],
             cost=CATALOG[name].get("cost", 0.0) if ok else 0.0)
    try:
        memory.set(f"connect:last:{name}", json.dumps({"ok": ok, "at": datetime.now(timezone.utc).isoformat(),
                                                       "error": error[:200]}))
    except Exception:
        pass


def _table(memory) -> None:
    from .markets import API_CALLS_SQL  # noqa: PLC0415
    memory.db.executescript(API_CALLS_SQL)


def report(memory, name: str, ok: bool, error: str = "") -> None:
    """A service that sends on its own (the free models) says how its last call went, for the status."""
    if memory is None or name not in CATALOG:
        return
    try:
        memory.set(f"connect:last:{name}", json.dumps({"ok": ok, "at": datetime.now(timezone.utc).isoformat(),
                                                       "error": error[:200]}))
    except Exception:
        pass


def reason_of(got) -> str:
    """What a service said when it refused, short and without tokens."""
    if isinstance(got, (bytes, bytearray)):
        got = got[:400].decode("utf-8", "replace")
    if isinstance(got, str):
        try:
            got = json.loads(got)
        except ValueError:
            if re.search(r"(?i)<(?:!doctype|html|body|head|div|style)\b", got[:200]):
                return "a web page instead of data (the service may be blocking requests from servers)"
            return " ".join(got.split())[:200]
    if isinstance(got, dict):
        got = {k: v for k, v in got.items() if "token" not in k.lower()}
        text = " ".join(str(v) for k, v in got.items() if k.lower() in ("errormessage", "message", "error", "detail"))
        return " ".join((text or json.dumps(got)).split())[:200]
    return " ".join(str(got or "").split())[:200]


def call_url(memory, name: str, urls: list[str], *, data: bytes | None = None, headers: dict | None = None,
             raw: bool = False, fetch=None, purpose: str = "", personal: bool = False, endpoint: str = "",
             method: str = ""):
    """The one place outside calls go through: tries each url (a backup host only when one can't be reached),
    retries once on a 5xx or timeout, logs it, and returns JSON (or bytes with raw=True)."""
    entry = CATALOG.get(name)
    if entry is None:
        raise ConnectError(name, f"{name} isn't in Buddy Connect's catalog.")
    if is_off(memory, name):
        raise ConnectError(name, f"{entry['title']} is disconnected (you switched it off on the Security page).", 403)
    if personal and entry.get("privacy") != "personal":
        raise ConnectError(name, f"{entry['title']} may not see personal data, so I didn't send this there.")
    if personal and entry.get("group") == "AI models":  # Buddy Maestro's rule: only Claude sees the owner's data
        from . import maestro  # noqa: PLC0415
        if not maestro.may_see(name, True):
            raise ConnectError(name, f"{entry['title']} may not see personal data: that goes to Claude only.")
    if not _rate_ok(name):
        raise ConnectError(name, f"{entry['title']}: too many calls this minute; try again shortly.", 429)
    fetch = fetch or _transport
    endpoint = endpoint or urllib.parse.urlparse(urls[0]).path[-60:]
    started = time.monotonic()
    last: Exception | None = None
    for url in urls:
        for attempt in (0, 1):
            try:
                body = fetch(url, data, headers, method) if method else fetch(url, data, headers)
            except urllib.error.HTTPError as e:
                said = reason_of(e.read(400) if hasattr(e, "read") else "")
                if e.code >= 500 and attempt == 0 and data is None and not method:  # reads only: never re-send
                    last = e
                    continue
                _note(memory, name, False, endpoint, time.monotonic() - started, f"HTTP {e.code}: {said}", purpose)
                raise ConnectError(name, f"{entry['title']} said HTTP {e.code}" + (f": {said}" if said else ""),
                                   e.code, said) from e
            except (urllib.error.URLError, OSError, TimeoutError) as e:
                last = e
                if attempt == 0 and isinstance(e, TimeoutError) and data is None and not method:
                    continue
                break  # can't reach this host: the next one, if any
            else:
                _note(memory, name, True, endpoint, time.monotonic() - started, purpose=purpose)
                if raw or isinstance(body, (dict, list)):
                    return body
                try:
                    return json.loads(body or b"null")
                except ValueError as e:
                    _note(memory, name, False, endpoint, 0, "not JSON", purpose)
                    raise ConnectError(name, f"{entry['title']} answered with something that isn't data.",
                                       200, reason_of(body)) from e
    _note(memory, name, False, endpoint, time.monotonic() - started, f"unreachable: {last}", purpose)
    raise ConnectError(name, f"{entry['title']} can't be reached right now.", 0, str(last)[:200])


def _redact(path: str) -> str:
    """What the logs keep of a path: Plivo's account id (it's in every path) and any key passed in the address
    (apikey=, api_key=, api_token=, key=, token=) are left out."""
    path = re.sub(r"/Account/[^/]+", "/Account/~", path)
    return re.sub(r"(?i)\b(api_?key|api_?token|key|token|access_token)=[^&]+", r"\1=~", path)


def call(memory, name: str, path: str = "", *, data: bytes | None = None, json_body=None, headers: dict | None = None,
         raw: bool = False, fetch=None, env=None, purpose: str = "", personal: bool = False, method: str = ""):
    """Call a catalog service by name and path: its hosts in order, with its key added."""
    entry = CATALOG[name]
    auth = entry.get("auth") or {}
    headers = dict(headers or {})
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers.setdefault("Content-Type", "application/json")
    if auth.get("type") == "header":
        key = _secret(env, auth["secret"])
        if not key:
            raise ConnectError(name, f"{entry['title']} isn't set up: sudo bash /opt/buddy/deploy/set.sh "
                                     f"{auth['secret']}")
        headers[auth.get("header", "Authorization")] = auth.get("prefix", "") + key
    elif auth.get("type") == "basic":
        user, password = _secret(env, auth["fields"]["user"]), _secret(env, auth["fields"]["password"])
        if not (user and password):
            raise ConnectError(name, f"{entry['title']} isn't set up: {setup_hint(name)}")
        headers["Authorization"] = "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()
    urls = [h + path for h in (entry["hosts"][:1] if entry.get("no_backup") else entry["hosts"])]
    return call_url(memory, name, urls, data=data, headers=headers, raw=raw, fetch=fetch, purpose=purpose,
                    personal=personal, endpoint=_redact(path)[:60], method=method)


def token(memory, name: str, *, fresh: bool = False, env=None, fetch=None) -> str:
    """A sign-in token for a username-and-password service: kept and reused for its lifetime, and a failed
    sign-in isn't retried within the hour (services limit how often tokens may be minted)."""
    entry = CATALOG[name]
    auth = entry["auth"]
    values = {field: _secret(env, setting) for field, setting in auth["fields"].items()}
    if not all(values.values()):
        settings = " and ".join(auth["fields"].values())
        raise ConnectError(name, f"{entry['title']} needs its login: sudo bash /opt/buddy/deploy/set.sh {settings}")
    key = auth.get("memory_key") or f"connect:token:{name}"
    try:
        saved = json.loads(memory.get(key) or "{}") if memory is not None else {}
    except ValueError:
        saved = {}
    young = saved.get("at") and datetime.fromisoformat(saved["at"]) > \
        datetime.now(timezone.utc) - timedelta(hours=auth.get("hours", 23))
    if saved.get("token") and young and not fresh:
        return saved["token"]
    if memory is not None:
        from .tools import local_now  # noqa: PLC0415
        hour = local_now().strftime("%Y-%m-%dT%H")
        tried = f"{key.replace('token', 'token_tried', 1)}"
        if memory.get(tried) == hour:
            if saved.get("token") and not fresh:
                return saved["token"]
            raise ConnectError(name, f"{entry['title']} didn't give a token this hour; I'll try again later.")
        memory.set(tried, hour)
    body, ctype = multipart(values)
    got = call_url(memory, name, [h + auth["login"] for h in entry["hosts"]], data=body,
                   headers={"Content-Type": ctype}, fetch=fetch, endpoint=auth["login"])
    value = (got or {}).get("UserToken") if isinstance(got, dict) and \
        got.get("Authenticated") in (True, "True", "true") else ""
    if not value:
        said = reason_of(got)
        raise ConnectError(name, f"{entry['title']} didn't accept the username and password"
                                 + (f"; it said: {said}" if said else "") + ".", 200, said)
    if memory is not None:
        memory.set(key, json.dumps({"token": value, "at": datetime.now(timezone.utc).isoformat()}))
    return value


def setup_hint(name: str) -> str:
    """The command that saves this service's secret(s) on the server ('' when it needs none)."""
    if CATALOG[name].get("setup_command"):
        return CATALOG[name]["setup_command"]
    auth = CATALOG[name].get("auth") or {}
    names = list(auth["fields"].values()) if auth.get("type") in ("token", "basic") else [auth["secret"]] \
        if auth.get("secret") else []
    return "; ".join(f"sudo bash /opt/buddy/deploy/set.sh {n}" for n in names)


def oauth_token(memory, name: str, *, env=None, fetch=None, fresh: bool = False) -> str:
    """An access token from a saved OAuth refresh token (Google's sign-in): kept until a minute before it expires,
    then renewed. The refresh token itself never leaves the server's settings."""
    entry = CATALOG[name]
    auth = entry["auth"]
    f = {k: _secret(env, v) for k, v in auth["fields"].items()}
    if not all(f.values()):
        raise ConnectError(name, f"{entry['title']} isn't linked yet: {setup_hint(name)}")
    key = f"connect:oauth:{name}"
    try:
        saved = json.loads(memory.get(key) or "{}") if memory is not None else {}
    except ValueError:
        saved = {}
    if saved.get("token") and saved.get("until", 0) > time.time() + 60 and not fresh:
        return saved["token"]
    body = urllib.parse.urlencode({"client_id": f["client_id"], "client_secret": f["client_secret"],
                                   "refresh_token": f["refresh_token"], "grant_type": "refresh_token"}).encode()
    try:
        got = call_url(memory, name, [auth["token_url"]], data=body, endpoint="/token", fetch=fetch,
                       headers={"Content-Type": "application/x-www-form-urlencoded"})
    except ConnectError as e:
        if e.status in (400, 401):
            raise ConnectError(name, f"Google no longer accepts Buddy's link to {entry['title']} ({e.reason}): "
                                     f"link it again with {setup_hint(name)}", e.status, e.reason) from e
        raise
    value = (got or {}).get("access_token", "")
    if not value:
        raise ConnectError(name, f"Google didn't give an access token for {entry['title']}.")
    if memory is not None:
        memory.set(key, json.dumps({"token": value, "until": time.time() + int(got.get("expires_in", 3600))}))
    return value


def health(name: str, memory=None, env=None, fetch=None) -> tuple[bool, str]:
    """One small real request (sign-in, or a cheap read) and what came back."""
    entry = CATALOG[name]
    check = entry.get("health")
    if not check:
        return False, "no health check yet (moves to Buddy Connect in a later stage)"
    if not configured(name, env):
        return False, "not set up"
    try:
        if check.get("custom"):
            import importlib  # noqa: PLC0415
            mod, fn = check["custom"].rsplit(".", 1)
            getattr(importlib.import_module(f"buddy.{mod}"), fn)(memory, env=env, fetch=fetch)
        elif check.get("login"):
            token(None, name, fresh=True, env=env, fetch=fetch)
        else:
            extra = {h: _secret(env, v) for h, v in (check.get("headers_from") or {}).items()}
            if extra:  # services whose key is more than one header: sent as given, not added by call()
                call_url(memory, name, [entry["hosts"][0] + check["path"]], headers=extra, fetch=fetch,
                         purpose="health")
            else:
                path = check["path"]
                if check.get("key_param"):  # a service that takes its key in the address
                    path += ("&" if "?" in path else "?") + urllib.parse.urlencode(
                        {check["key_param"]: _secret(env, entry["auth"]["secret"])})
                got = call(memory, name, path, json_body=check.get("json"), env=env, fetch=fetch,
                           purpose="health", raw=bool(check.get("raw")))
                # Some services answer a wrong key with "200 OK" and put the refusal in the answer itself.
                if isinstance(got, dict) and check.get("refused") and got.get(check["refused"]):
                    raise ConnectError(name, f"{entry['title']} refused the key: {reason_of(got[check['refused']])}",
                                       401)
                if isinstance(got, dict) and check.get("expect") and check["expect"] not in got:
                    raise ConnectError(name, f"{entry['title']} answered, but not with what a working key gets: "
                                             f"{reason_of(got)}", 200)
        return True, "ok"
    except ConnectError as e:
        return False, str(e)


MODEL_NAMES = {"github_models": ("github",), "openrouter": ("openrouter", "deepseek")}  # model_calls' names


def status(memory, env=None) -> list[dict]:
    """Every service: set up or not, last result, calls and cost this month. The last result is the newest of
    what Buddy Connect noted and the service's real last call in the logs Buddy keeps (API calls; model calls for
    Claude and the free models), so services used before Buddy Connect existed show their true state too."""
    since = datetime.now(timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    usage, latest = {}, {}
    try:
        _table(memory)
        for r in memory.db.execute("SELECT provider, COUNT(*) AS n, SUM(1 - ok) AS bad, SUM(cost_usd) AS usd "
                                   "FROM api_calls WHERE at >= ? GROUP BY provider", (since,)):
            usage[r["provider"]] = (r["n"], r["bad"] or 0, r["usd"] or 0.0)
        for r in memory.db.execute("SELECT provider, at, ok, error FROM api_calls WHERE id IN "
                                   "(SELECT MAX(id) FROM api_calls GROUP BY provider)"):
            latest[r["provider"]] = {"ok": bool(r["ok"]), "at": r["at"], "error": r["error"] or ""}
    except Exception:
        pass
    m_usage, m_latest = {}, {}  # Claude and the free models: their calls are in model_calls (own names)
    try:
        # A request the Privacy Gateway kept from a model was never sent: it is not a call and not a failure.
        for r in memory.db.execute("SELECT provider, COUNT(*) AS n, SUM(1 - ok) AS bad, SUM(cost_usd) AS usd "
                                   f"FROM model_calls WHERE at >= ? AND {NOT_HELD_BACK} GROUP BY provider", (since,)):
            m_usage[r["provider"]] = (r["n"], r["bad"] or 0, r["usd"] or 0.0)
        for r in memory.db.execute("SELECT provider, at, ok, stop FROM model_calls WHERE id IN "
                                   f"(SELECT MAX(id) FROM model_calls WHERE {NOT_HELD_BACK} GROUP BY provider)"):
            m_latest[r["provider"]] = {"ok": bool(r["ok"]), "at": r["at"], "error": "" if r["ok"] else r["stop"] or ""}
    except Exception:
        pass
    out = []
    for name, entry in CATALOG.items():
        try:
            last = json.loads(memory.get(f"connect:last:{name}") or "{}")
        except ValueError:
            last = {}
        if "PrivacyBlocked" in str(last.get("error", "")):  # noted by an earlier version as the service's failure
            last = {}
        is_model = bool(entry.get("reports")) or name == "claude"
        aliases = MODEL_NAMES.get(name, (name,)) if is_model else (name,)
        src_latest, src_usage = (m_latest, m_usage) if is_model else (latest, usage)
        logged = [src_latest[n] for n in aliases if n in src_latest]
        newest = max(logged, key=lambda x: x["at"]) if logged else {}
        if newest and newest["at"] > last.get("at", ""):
            last = newest
        n, bad, usd = 0, 0, 0.0
        for alias in aliases:
            a, b, c = src_usage.get(alias, (0, 0, 0.0))
            n, bad, usd = n + a, bad + b, usd + c
        if entry.get("retired"):  # not used any more: its old failures are no one's to fix
            last = {}
        out.append({"name": name, "group": group_of(name), "title": entry["title"],
                    "used_for": entry.get("retired") or entry.get("used_for", ""),
                    "privacy": entry.get("privacy", "public"), "set_up": configured(name, env),
                    "in_connect": bool(entry.get("moved") or entry.get("reports")), "last_ok": last.get("ok"),
                    "last_at": last.get("at", ""), "last_error": last.get("error", ""), "calls_this_month": n,
                    "failed_this_month": bad, "cost_this_month": round(usd, 4), "can_test": bool(entry.get("health")),
                    "setup": setup_hint(name), "missing_keys": missing_keys(name, env),
                    "terms": entry.get("terms", ""), "approval": entry.get("approval", ""),
                    "expired": _expired(memory, name)})
        if entry.get("link") and configured(name, env):  # set up on the server; each user still signs in (Connect)
            row = out[-1]
            row["can_link"] = True
            row["linked"] = linked(name, memory, env)
            if not row["linked"]:
                row.update(set_up=False, setup="")
    for row in out:
        row["state"] = state_of(row)
    return out


def _expired(memory, name: str) -> str:
    """Why a service's sign-in expired (connecthub), or ""."""
    try:
        from . import connecthub  # noqa: PLC0415
        return connecthub.expired(memory, name) if memory is not None else ""
    except Exception:
        return ""


def _link_module(name: str):
    import importlib  # noqa: PLC0415
    return importlib.import_module(f"buddy.{CATALOG[name]['link']}")


def linked(name: str, memory, env=None) -> bool:
    """A service each user signs in to (catalog "link"): has this one?"""
    try:
        return bool(_link_module(name).linked(memory, env))
    except Exception:
        return False


def start_link(name: str, memory, env=None) -> dict:
    """The sign-in link for a service each user connects themselves: {"url", "minutes"}."""
    if not CATALOG.get(name, {}).get("link"):
        raise ConnectError(name, f"{name} isn't connected by signing in.")
    return _link_module(name).start_link(memory, env)


def finish_link(name: str, memory, code: str, state: str, env=None, fetch=None) -> dict:
    if not CATALOG.get(name, {}).get("link"):
        raise ConnectError(name, f"{name} isn't connected by signing in.")
    return _link_module(name).finish_link(memory, code, state, env=env, fetch=fetch)


# How the Connections screen orders a service: what needs the owner first, then what works, then what's idle.
NOT_HELD_BACK = "stop NOT LIKE '%PrivacyBlocked%'"  # model_calls rows that were really sent
STATES = ["expired", "failing", "missing_keys", "working", "unused", "needs_approval", "not_set_up"]
ATTENTION = ("expired", "failing", "missing_keys")


def state_of(row: dict) -> str:
    """One word for a status row: expired (set up, but the service refused Buddy's sign-in: connect again),
    failing (set up, last call failed), missing_keys (half set up), working, unused (set up, never called),
    needs_approval (the service opens its data only to developers it approved, and it isn't set up) or
    not_set_up."""
    if row.get("approval") and not row.get("set_up"):
        return "needs_approval"
    if row.get("expired") and row.get("set_up"):
        return "expired"
    if row.get("missing_keys"):
        return "missing_keys"
    if not row.get("set_up"):
        return "not_set_up"
    if row.get("last_ok") is False:
        return "failing"
    return "working" if row.get("last_ok") else "unused"


def arrange(rows: list[dict]) -> list[dict]:
    """The status rows as the app shows them: "Needs attention" (failing or missing keys) on top, then each area in
    GROUPS order with the set-up services (working, then unused), then "Not set up" at the bottom. Every row is in
    exactly one section; within a section by state, then area, then title. Sections with nothing are left out."""
    order = {g: i for i, g in enumerate(GROUPS)}

    def key(r):
        st = r.get("state") or state_of(r)
        return (STATES.index(st), order.get(r.get("group"), len(GROUPS)), (r.get("title") or "").lower())

    attention, by_group, idle = [], {}, []
    for r in sorted(rows, key=key):
        st = r.get("state") or state_of(r)
        if st in ATTENTION:
            attention.append(r)
        elif st in ("not_set_up", "needs_approval"):
            idle.append(r)
        else:
            by_group.setdefault(r.get("group") or "Other", []).append(r)
    sections = []
    if attention:
        sections.append({"title": "Needs attention", "kind": "attention", "names": [r["name"] for r in attention]})
    for g in sorted(by_group, key=lambda g: (order.get(g, len(GROUPS)), g)):
        sections.append({"title": g, "kind": "group", "names": [r["name"] for r in by_group[g]]})
    if idle:
        sections.append({"title": "Not set up", "kind": "not_set_up", "names": [r["name"] for r in idle]})
    return sections


TOOL = {
    "name": "connections",
    "description": "Buddy Connect: every outside service Buddy uses (search, transit feeds, markets, banks, flights, "
    "weather, free AI models...), whether it's set up, whether its last call worked and why not, and calls and cost "
    "this month. find: the services that can do a job (query, e.g. 'train delays', 'stock prices', 'flight status') "
    "with their state, and how to attach (set up) one that isn't; use it when a task needs an outside service you "
    "aren't sure is available, or a tool says a service isn't set up. It shows the best five in full and names "
    "every other match with its state: before saying a service is not attached, find it by its own name. list: all of them; test: one small real "
    "request to one service (name); link: the sign-in link for a service each user connects to their own account "
    "(name, e.g. oura): give it to them to open, it's valid 15 minutes.",
    "input_schema": {"type": "object", "properties": {
        "action": {"type": "string", "enum": ["find", "list", "test", "link"]},
        "query": {"type": "string", "description": "find: the job or the service, in a few words"},
        "name": {"type": "string", "description": "test: the service, e.g. njt_rail, njt_bus, serper, mta, path"}},
        "required": ["action"], "additionalProperties": False},
}


def find(query: str, memory=None, env=None) -> list[dict]:
    """The catalog services that match a job or a name, best first (words in the title and what it's used for)."""
    import re  # noqa: PLC0415
    words = [w for w in re.findall(r"[a-z0-9]+", (query or "").lower()) if len(w) > 2]
    rows = status(memory, env) if memory is not None else [
        {"name": n, "title": e["title"], "used_for": e.get("used_for", ""), "set_up": configured(n, env),
         "last_ok": None, "last_error": "", "setup": setup_hint(n), "group": group_of(n)}
        for n, e in CATALOG.items()]
    scored = []
    for r in rows:
        hay = f"{r['name']} {r['title']} {r['used_for']} {r['group']}".lower().replace("_", " ")
        score = sum(2 if re.search(rf"\b{re.escape(w)}", hay) else 0 for w in words)
        if score:
            scored.append((score, r))
    return [r for _, r in sorted(scored, key=lambda x: -x[0])]


def _short_state(row: dict) -> str:
    if not row.get("set_up"):
        return "not connected" if row.get("can_link") else "not attached"
    return "working" if row.get("last_ok") else "failing" if row.get("last_ok") is False else "attached, not used yet"


def run_tool(memory, args: dict) -> str:
    if args.get("action") == "find":
        found = find(args.get("query", ""), memory)
        if not found:
            return ("No service in Buddy Connect does that yet. A new one can be added to its catalog (a code change: "
                    "offer to send it to Claude Code).")
        lines = []
        for r in found[:5]:
            if not r["set_up"] and r.get("can_link"):
                lines.append(f"- {r['title']} ({r['used_for']}): not connected yet. They connect their own account: "
                             f"Connections > {r['group']} > {r['title']} > Connect (or the link action)")
            elif not r["set_up"]:
                lines.append(f"- {r['title']} ({r['used_for']}): not attached. To attach it, on the server: "
                             f"{r['setup'] or 'nothing to set'}; then sudo systemctl restart buddy")
            else:
                state = "working" if r["last_ok"] else (f"failing: {r['last_error']}" if r["last_ok"] is False
                                                        else "attached, not used yet")
                lines.append(f"- {r['title']} ({r['used_for']}): {state}")
        if len(found) > 5:  # never let the cut make an attached service look absent: name every other match
            rest = "; ".join(f"{r['title']}: {_short_state(r)}" for r in found[5:])
            lines.append(f"Also matching ({len(found) - 5} more; ask for one by name for its details): {rest}")
        return "Services for that:\n" + "\n".join(lines)
    if args.get("action") == "link":
        name = (args.get("name") or "").strip()
        if name not in CATALOG:
            return f"No service called {name!r}. Known: {', '.join(CATALOG)}."
        got = start_link(name, memory)
        return (f"Sign-in link for {CATALOG[name]['title']} (valid {got['minutes']} minutes, open it on a device on "
                f"the Buddy network): {got['url']}")
    if args.get("action") == "test":
        name = (args.get("name") or "").strip()
        if name not in CATALOG:
            return f"No service called {name!r}. Known: {', '.join(CATALOG)}."
        ok, said = health(name, memory)
        return f"{CATALOG[name]['title']}: {'working' if ok else 'not working'} ({said})."
    rows = []
    every = status(memory)
    order = {g: i for i, g in enumerate(GROUPS)}
    group = ""
    for s in sorted(every, key=lambda x: (order.get(x["group"], len(GROUPS)), x["title"])):
        if s["group"] != group:
            group = s["group"]
            rows.append(f"{group}:")
        state = "not set up" if not s["set_up"] else ("working" if s["last_ok"] else
                                                      f"failing: {s['last_error']}" if s["last_ok"] is False
                                                      else "set up, not used yet")
        rows.append(f"  - {s['title']}: {state}; {s['calls_this_month']} calls this month"
                    + (f", ${s['cost_this_month']:.2f}" if s["cost_this_month"] else "")
                    + ("" if s["in_connect"] else " (moves to Buddy Connect later)"))
    return "Buddy Connect, every outside service:\n" + "\n".join(rows)
