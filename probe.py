import requests, time
H={"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36","Accept":"*/*","Accept-Language":"en-US,en;q=0.9"}
tests={
 "fred60":"https://fred.stlouisfed.org/graph/fredgraph.csv?id=DCOILBRENTEU&cosd=2026-11-01",
 "stooq_spx":"https://stooq.com/q/d/l/?s=^spx&i=d",
 "stooq_brent":"https://stooq.com/q/d/l/?s=cb.f&i=d",
 "stooq_jse":"https://stooq.com/q/d/l/?s=^jalsh&i=d",
 "stooq_l_xau":"https://stooq.com/q/l/?s=xauusd&f=sd2t2ohlcv&h&e=csv",
 "treasury":"https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/2026/all?type=daily_treasury_yield_curve&field_tdr_date_value=2026&page&_format=csv",
 "yahoo_spark":"https://query1.finance.yahoo.com/v7/finance/spark?symbols=BZ%3DF,%5EGSPC&range=1mo&interval=1d",
 "yahoo_chart_q1":"https://query1.finance.yahoo.com/v8/finance/chart/BZ=F?range=1mo&interval=1d",
 "cnbc_quote":"https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=@LCO.1|.SPX|.JALSH|US10Y|.DXY|EEM&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json",
 "eia_brent":"https://www.eia.gov/dnav/pet/hist_xls/RBRTEd.xls",
 "guardian_uk":"https://www.theguardian.com/uk/business/rss",
 "guardian_econ":"https://www.theguardian.com/business/economics/rss",
 "businesstech":"https://businesstech.co.za/news/feed/",
 "news24_biz":"https://feeds.capi24.com/v1/Search/articles/news24/Business/rss",
 "iol_biz":"https://iol.co.za/rss/iol/business-report/",
 "citizen_biz":"https://www.citizen.co.za/business/feed/",
 "dailymav_biz":"https://www.dailymaverick.co.za/section/business-maverick/feed/",
 "gnews_sa":"https://news.google.com/rss/search?q=South+Africa+economy&hl=en-ZA&gl=ZA&ceid=ZA:en",
 "ft_rss":"https://www.ft.com/global-economy?format=rss",
 "aljaz_econ":"https://www.aljazeera.com/xml/rss/all.xml",
}
for k,u in tests.items():
    t=time.time()
    try:
        r=requests.get(u,headers=H,timeout=45)
        body=r.text[:160].replace("\n"," | ")
        print(f"PROBE {k}: {r.status_code} {len(r.content)}B {time.time()-t:.1f}s :: {body}")
    except Exception as e:
        print(f"PROBE {k}: FAIL {time.time()-t:.1f}s :: {e}")
