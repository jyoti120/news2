# news1.py
"""
Streamlit F&O News Aggregator (robust import & fallback)
 - Tries to import feedparser and auto-installs if missing
 - Falls back to a lightweight RSS parser if install isn't allowed
"""

import sys
import subprocess
import importlib
import logging
from datetime import datetime, timedelta

# --- try to ensure required packages are available ---
def ensure_package(name, import_name=None):
    """Try to import a package; if missing, attempt pip install and import again."""
    import_name = import_name or name
    try:
        return importlib.import_module(import_name)
    except Exception:
        try:
            print(f"Package '{name}' not found, attempting to install...")
            subprocess.check_call([sys.executable, "-m", "pip", "install", name])
            return importlib.import_module(import_name)
        except Exception as e:
            logging.warning(f"Could not install/import '{name}': {e}")
            return None

# Try feedparser first; fallback to None and we'll use a custom RSS parser
feedparser = ensure_package("feedparser")
requests = ensure_package("requests")
dateutil_parser = ensure_package("python-dateutil", "dateutil.parser")

# --- fallback RSS parser (simple) if feedparser is not available ---
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

def parse_rss_via_requests(url):
    """Simple RSS parser using requests + ElementTree. Returns list of dicts."""
    if requests is None:
        raise RuntimeError("requests module is required for RSS fallback but is not available.")
    resp = requests.get(url, timeout=15, headers={"User-Agent": "news-aggregator/1.0"})
    resp.raise_for_status()
    text = resp.content
    root = ET.fromstring(text)
    items = []
    # RSS can have channel/item or feed/entry (Atom)
    for item in root.findall(".//item") + root.findall(".//entry"):
        title_el = item.find("title")
        link_el = item.find("link")
        # for Atom, link may be an element with href attribute
        link = None
        if link_el is not None:
            link = link_el.text or link_el.get("href")
        else:
            # try <link href="..."/>
            link_attr = item.find(".//link[@href]")
            if link_attr is not None:
                link = link_attr.get("href")
        pub_el = item.find("pubDate") or item.find("published") or item.find("updated")
        pub = None
        if pub_el is not None and pub_el.text:
            try:
                pub = parsedate_to_datetime(pub_el.text)
            except Exception:
                try:
                    if dateutil_parser:
                        pub = dateutil_parser.parse(pub_el.text)
                except Exception:
                    pub = None
        items.append({
            "title": title_el.text.strip() if title_el is not None and title_el.text else "(no title)",
            "link": link or "",
            "published": pub.isoformat() if isinstance(pub, datetime) else ""
        })
    return items

# --- wrapper to fetch RSS with either feedparser or fallback ---
def fetch_rss(url, source_name="RSS"):
    try:
        if feedparser:
            feed = feedparser.parse(url)
            entries = []
            for e in feed.entries:
                # determine published datetime
                published = ""
                if hasattr(e, "published"):
                    published = e.get("published")
                elif hasattr(e, "updated"):
                    published = e.get("updated")
                elif "published_parsed" in e:
                    try:
                        published = datetime(*e.published_parsed[:6]).isoformat()
                    except Exception:
                        published = ""
                entries.append({
                    "source": source_name,
                    "title": e.get("title", "(no title)"),
                    "link": e.get("link", ""),
                    "published": published
                })
            return entries
        else:
            # fallback
            parsed = parse_rss_via_requests(url)
            for p in parsed:
                p.setdefault("source", source_name)
            return parsed
    except Exception as exc:
        logging.exception(f"Failed to fetch/parse RSS {url}: {exc}")
        return []

# --- Streamlit app UI ---
import streamlit as st
import pandas as pd

st.set_page_config(page_title="F&O News (robust)", layout="wide")
st.title("📰 F&O News Aggregator (Robust import & fallback)")

st.sidebar.header("Filters")
stock = st.sidebar.text_input("Stock symbol (e.g. WIPRO, INFY, TCS):", value="WIPRO").upper()
sources = st.sidebar.multiselect(
    "News sources (RSS):",
    ["Google News", "Yahoo Finance", "Bloomberg"],
    default=["Google News", "Yahoo Finance"]
)
period = st.sidebar.selectbox("Time range:", ["Last 1 Week", "Last 1 Month", "Last 3 Months", "Last 6 Months"])
days_map = {"Last 1 Week":7, "Last 1 Month":30, "Last 3 Months":90, "Last 6 Months":180}
days = days_map[period]
cutoff = datetime.now() - timedelta(days=days)
st.sidebar.markdown(f"Showing articles from **{cutoff.date()}** to **{datetime.now().date()}**")

# Typical RSS endpoints (these are general and may produce & filter by query)
def google_news_rss_for(q):
    return f"https://news.google.com/rss/search?q={q}+stock+india&hl=en-IN&gl=IN&ceid=IN:en"

def yahoo_finance_rss_for(q):
    # Yahoo's public feed: headlines for a ticker (may not always be populated)
    return f"https://feeds.finance.yahoo.com/rss/2.0/headline?s={q}.NS&region=IN&lang=en-IN"

def bloomberg_rss_for(q):
    # Bloomberg does not provide a per-ticker free RSS easily; use general markets feed as fallback
    return "https://www.bloomberg.com/markets/rss"

# gather articles
articles = []
if "Google News" in sources:
    articles += fetch_rss(google_news_rss_for(stock), "Google News")
if "Yahoo Finance" in sources:
    articles += fetch_rss(yahoo_finance_rss_for(stock), "Yahoo Finance")
if "Bloomberg" in sources:
    articles += fetch_rss(bloomberg_rss_for(stock), "Bloomberg")

# normalize DataFrame
if not articles:
    st.warning("No articles fetched. Check network access, RSS URLs or installed packages.")
else:
    df = pd.DataFrame(articles)
    # parse published to datetime where possible
    def parse_pub(x):
        if not x:
            return pd.NaT
        try:
            # try ISO parse
            return pd.to_datetime(x)
        except Exception:
            try:
                if dateutil_parser:
                    return pd.to_datetime(dateutil_parser.parse(x))
            except Exception:
                try:
                    return parsedate_to_datetime(x)
                except Exception:
                    return pd.NaT
    df["published_dt"] = df["published"].apply(parse_pub)
    df = df.sort_values("published_dt", ascending=False)
    # filter by cutoff
    if "published_dt" in df.columns:
        df = df[(df["published_dt"].isna()) | (df["published_dt"] >= pd.Timestamp(cutoff))]
    st.success(f"Found {len(df)} articles for {stock} (sources: {', '.join(sources)})")
    # show table and cards
    with st.expander("Articles table"):
        st.dataframe(df[["source","title","link","published_dt"]].rename(columns={"published_dt":"published"}).fillna(""))
    for _, row in df.iterrows():
        pub_str = row["published_dt"].strftime("%Y-%m-%d %H:%M") if pd.notna(row["published_dt"]) else row.get("published","")
        st.markdown(
            f"""
            <div style="padding:12px;margin:8px 0;border-radius:8px;background:#f7f7f9;">
              <b>🗞 {row['title']}</b><br>
              <small>Source: {row['source']} | Published: {pub_str}</small><br>
              <a href="{row['link']}" target="_blank">🔗 Read</a>
            </div>
            """, unsafe_allow_html=True
        )

st.markdown("---")
st.caption("If you saw 'could not install' warnings, either install feedparser and requests manually: `pip install feedparser requests python-dateutil`")
