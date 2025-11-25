# app.py
"""
ViralScope — Clean & Fixed Version
- Inline API_KEY is present below (keep private).
- Run: streamlit run app.py
"""

import streamlit as st
import requests
from datetime import datetime, timedelta
import re
import csv
import io
import os
import math
import uuid
import sqlite3
import pandas as pd

# -------------------------
# Configuration (INLINE API KEY)
# -------------------------
API_KEY = "AIzaSyC8nrFFraG69j9B_34t61W9xvK3-Ptl2UM"  # <<-- inlined (keep private)
YOUTUBE_SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"
YOUTUBE_VIDEO_URL = "https://www.googleapis.com/youtube/v3/videos"
YOUTUBE_CHANNEL_URL = "https://www.googleapis.com/youtube/v3/channels"
DB_FILE = "viral_scope.db"

# -------------------------
# Utility functions
# -------------------------
def parse_iso8601_duration_to_seconds(duration):
    if not duration or not duration.startswith("PT"):
        return 0
    hours = minutes = seconds = 0
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", duration)
    if m:
        h, mm, s = m.groups()
        hours = int(h) if h else 0
        minutes = int(mm) if mm else 0
        seconds = int(s) if s else 0
        return hours * 3600 + minutes * 60 + seconds
    # fallback for fractional or unusual formats
    numbers = re.findall(r"(\d+\.?\d*)([HMS])", duration)
    total = 0.0
    for val, unit in numbers:
        valf = float(val)
        if unit == "H":
            total += valf * 3600
        elif unit == "M":
            total += valf * 60
        elif unit == "S":
            total += valf
    return int(total)

def seconds_to_readable(seconds):
    if seconds is None:
        return "N/A"
    s = int(seconds)
    if s < 60:
        return f"{s}s"
    m, s = divmod(s, 60)
    if m < 60:
        return f"{m}m {s}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"

def safe_int(x):
    try:
        return int(x)
    except:
        return 0

def parse_rfc3339_to_datetime(ts):
    if not ts:
        return None
    if ts.endswith("Z"):
        ts = ts[:-1]
    if "." in ts:
        ts = ts.split(".")[0]
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%S")
    except:
        try:
            return datetime.strptime(ts, "%Y-%m-%d")
        except:
            return None

def compute_virality_score(views, published_at, now=None):
    if not now:
        now = datetime.utcnow()
    if not published_at:
        days = 1.0
    else:
        days = max(1.0, (now - published_at).total_seconds() / (24*3600))
    vpd = views / days
    score = math.log10(1 + vpd) * 30  # tuned scaling
    return int(max(0, min(100, score)))

def monetization_likelihood(subs, avg_views_per_video, channel_age_months):
    s = 0.0
    if subs is None:
        subs = 0
    if subs >= 10000: s += 45
    elif subs >= 5000: s += 30
    elif subs >= 1000: s += 18
    elif subs >= 500: s += 8
    else: s += 2
    v = avg_views_per_video or 0
    if v >= 50000: s += 28
    elif v >= 10000: s += 20
    elif v >= 2000: s += 12
    elif v >= 500: s += 6
    else: s += 1
    age = channel_age_months or 0
    if age >= 36: s += 18
    elif age >= 12: s += 10
    elif age >= 6: s += 5
    else: s += 1
    return int(max(0, min(100, s)))

# -------------------------
# Database helpers
# -------------------------
def init_db():
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT,
            days INTEGER,
            keywords TEXT,
            notes TEXT
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS video_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            run_id TEXT,
            keyword TEXT,
            video_id TEXT,
            title TEXT,
            channel_id TEXT,
            channel_subs INTEGER,
            views INTEGER,
            likes INTEGER,
            comments INTEGER,
            duration_seconds INTEGER,
            published_at TEXT,
            virality INTEGER,
            monetization_likelihood INTEGER,
            saved_at TEXT
        )
    """)
    conn.commit()
    conn.close()

def save_run_to_db(run_id, started_at, days, keywords_list, notes, rows):
    conn = sqlite3.connect(DB_FILE)
    cur = conn.cursor()
    cur.execute("INSERT OR REPLACE INTO runs(run_id, started_at, days, keywords, notes) VALUES (?,?,?,?,?)",
                (run_id, started_at.isoformat(), days, ",".join(keywords_list), notes or ""))
    now = datetime.utcnow().isoformat()
    for r in rows:
        cur.execute("""
            INSERT INTO video_samples
            (run_id, keyword, video_id, title, channel_id, channel_subs, views, likes, comments, duration_seconds, published_at, virality, monetization_likelihood, saved_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            run_id,
            r.get("keyword"),
            r.get("video_id"),
            r.get("title"),
            r.get("channel_id"),
            r.get("channel_subs"),
            r.get("views"),
            r.get("likes"),
            r.get("comments"),
            r.get("duration_seconds"),
            r.get("published_at"),
            r.get("virality"),
            r.get("monetization_likelihood"),
            now
        ))
    conn.commit()
    conn.close()

def load_runs_summary():
    conn = sqlite3.connect(DB_FILE)
    df = pd.read_sql_query("SELECT * FROM runs ORDER BY started_at DESC", conn, parse_dates=["started_at"])
    conn.close()
    return df

def load_samples_for_channel(channel_id):
    conn = sqlite3.connect(DB_FILE)
    df = pd.read_sql_query("SELECT * FROM video_samples WHERE channel_id = ? ORDER BY saved_at", conn, params=(channel_id,), parse_dates=["published_at","saved_at"])
    conn.close()
    return df

def load_samples_for_video(video_id):
    conn = sqlite3.connect(DB_FILE)
    df = pd.read_sql_query("SELECT * FROM video_samples WHERE video_id = ? ORDER BY saved_at", conn, params=(video_id,), parse_dates=["published_at","saved_at"])
    conn.close()
    return df

# -------------------------
# UI styling & layout
# -------------------------
st.set_page_config(page_title="ViralScope", layout="wide")
st.markdown("""
<style>
body { background:#061029; color:#e7eef8; }
.block { padding:10px; border-radius:8px; margin-bottom:10px; background: linear-gradient(180deg, rgba(255,255,255,0.02), rgba(255,255,255,0.01)); border:1px solid rgba(124,92,255,0.08); }
.card { padding:12px; border-radius:10px; margin-bottom:10px; background:#071228; border:1px solid rgba(255,255,255,0.03); }
.small { color:#98a5b8; font-size:13px; }
.pill { display:inline-block; background:rgba(124,92,255,0.12); color:#a99bff; padding:6px 10px; border-radius:999px; font-weight:600; margin-right:6px; }
a { color:#9fb7ff; text-decoration:none; }
</style>
""", unsafe_allow_html=True)

# -------------------------
# Sidebar: inputs
# -------------------------
st.sidebar.title("Controls")
keywords_input = st.sidebar.text_area("Keywords (one per line)", value="Affair Relationship Stories\nReddit Cheating\nAITA Update", height=140)
keywords = [k.strip() for k in re.split(r"[\n,]+", keywords_input) if k.strip()]
days = st.sidebar.number_input("Search last N days", min_value=1, max_value=90, value=7)
results_per_keyword = st.sidebar.slider("Results per keyword", 1, 50, 8)
min_channel_subs = st.sidebar.number_input("Min channel subscribers (0 none)", min_value=0, value=0)
only_shorts = st.sidebar.checkbox("Only Shorts (avg duration < 60s)", value=False)
auto_save_csv = st.sidebar.checkbox("Auto-save CSV after run", value=True)
save_to_db = st.sidebar.checkbox("Save run to local DB", value=True)
show_raw = st.sidebar.checkbox("Show raw results table", value=False)
st.sidebar.markdown("Keep API key in this file private!")

# Initialize DB
init_db()

# -------------------------
# Main: Run scan
# -------------------------
st.title("ViralScope — Viral Finder")
st.write("Search recent videos for keywords and surface the fastest-growing content (virality = views/day).")

col1, col2 = st.columns([3, 1])
with col2:
    st.markdown("Quick stats")
    st.write(f"Keywords: {len(keywords)}")
    st.write(f"Days: {days}")
    st.write(f"Results/keyword: {results_per_keyword}")

note = st.text_input("Notes for this run (optional)")

if st.button("Run Scan"):
    if not API_KEY:
        st.error("API key missing in the file.")
        st.stop()
    if not keywords:
        st.warning("Add at least one keyword.")
        st.stop()

    now = datetime.utcnow()
    published_after = (now - timedelta(days=days)).isoformat("T") + "Z"

    prog = st.progress(0)
    status = st.empty()

    all_video_rows = []
    channel_map = {}  # channel_id -> {subs, published_at, sample_videos}

    try:
        for i, kw in enumerate(keywords, start=1):
            status.text(f"[{i}/{len(keywords)}] Searching: {kw}")
            search_params = {
                "part": "snippet",
                "q": kw,
                "type": "video",
                "order": "viewCount",
                "publishedAfter": published_after,
                "maxResults": results_per_keyword,
                "key": API_KEY
            }
            r = requests.get(YOUTUBE_SEARCH_URL, params=search_params)
            if r.status_code != 200:
                st.error(f"Search API error for '{kw}': {r.status_code} {r.text}")
                continue
            items = r.json().get("items", [])
            if not items:
                prog.progress(int(i/len(keywords)*100))
                continue

            video_ids = []
            ch_ids = []
            vid_to_kw = {}
            for it in items:
                vid = it.get("id", {}).get("videoId")
                if not vid:
                    continue
                video_ids.append(vid)
                cid = it.get("snippet", {}).get("channelId")
                if cid:
                    ch_ids.append(cid)
                vid_to_kw[vid] = kw

            if not video_ids:
                prog.progress(int(i/len(keywords)*100))
                continue

            # fetch videos details
            v_params = {
                "part": "snippet,statistics,contentDetails",
                "id": ",".join(video_ids),
                "key": API_KEY
            }
            vresp = requests.get(YOUTUBE_VIDEO_URL, params=v_params)
            if vresp.status_code != 200:
                st.error(f"Videos API error for '{kw}': {vresp.status_code} {vresp.text}")
                prog.progress(int(i/len(keywords)*100))
                continue
            vitems = vresp.json().get("items", [])

            # fetch new channels details
            new_ch_ids = [cid for cid in set(ch_ids) if cid not in channel_map]
            if new_ch_ids:
                ch_params = {"part": "snippet,statistics", "id": ",".join(new_ch_ids), "key": API_KEY}
                chresp = requests.get(YOUTUBE_CHANNEL_URL, params=ch_params)
                if chresp.status_code == 200:
                    for ch in chresp.json().get("items", []):
                        cid = ch.get("id")
                        subs = safe_int(ch.get("statistics", {}).get("subscriberCount", 0))
                        published_at = ch.get("snippet", {}).get("publishedAt")
                        channel_map[cid] = {"subs": subs, "published_at": published_at, "sample_videos": []}
                else:
                    # still continue; channel data might be missing
                    pass

            for vi in vitems:
                vid = vi.get("id")
                snip = vi.get("snippet", {})
                cid = snip.get("channelId")
                title = snip.get("title", "")
                description = (snip.get("description") or "")[:300]
                tags = snip.get("tags") or []
                publish_ts = snip.get("publishedAt")
                publish_dt = parse_rfc3339_to_datetime(publish_ts)
                stats = vi.get("statistics", {})
                views = safe_int(stats.get("viewCount", 0))
                likes = safe_int(stats.get("likeCount", 0))
                comments = safe_int(stats.get("commentCount", 0))
                duration_s = parse_iso8601_duration_to_seconds(vi.get("contentDetails", {}).get("duration", "PT0S"))
                virality = compute_virality_score(views, publish_dt, now=now)
                channel_subs = channel_map.get(cid, {}).get("subs")

                row = {
                    "keyword": vid_to_kw.get(vid, ""),
                    "video_id": vid,
                    "title": title,
                    "description": description,
                    "tags": ",".join(tags),
                    "url": f"https://www.youtube.com/watch?v={vid}",
                    "views": views,
                    "likes": likes,
                    "comments": comments,
                    "duration_seconds": duration_s,
                    "duration_readable": seconds_to_readable(duration_s),
                    "channel_id": cid,
                    "channel_subs": channel_subs,
                    "published_at": publish_dt.isoformat() if publish_dt else None,
                    "virality": virality,
                    "monetization_likelihood": None  # fill later at channel level
                }
                all_video_rows.append(row)
                if cid:
                    channel_map.setdefault(cid, channel_map.get(cid, {"subs": channel_subs, "published_at": None, "sample_videos": []}))
                    channel_map[cid]["sample_videos"].append(row)

            prog.progress(int(i/len(keywords)*100))

        status.text("Computing channel-level metrics...")
        # Build final channel cards
        channel_cards = []
        for cid, cinfo in channel_map.items():
            sv = cinfo.get("sample_videos", [])
            if not sv:
                continue
            sample_count = len(sv)
            avg_duration = sum(v["duration_seconds"] for v in sv) / sample_count
            avg_views_sample = sum(v["views"] for v in sv) / sample_count
            published_raw = cinfo.get("published_at")
            ch_published_dt = parse_rfc3339_to_datetime(published_raw) if published_raw else None
            if ch_published_dt:
                ch_age_months = max(0, (now.year - ch_published_dt.year) * 12 + (now.month - ch_published_dt.month))
            else:
                ch_age_months = None
            virality_list = [v["virality"] for v in sv]
            highest_virality = max(virality_list) if virality_list else 0
            median_virality = int(sorted(virality_list)[len(virality_list)//2]) if virality_list else 0
            subs = cinfo.get("subs", 0)
            monet = monetization_likelihood(subs, avg_views_sample, ch_age_months)
            # set monetization for sample videos
            for v in sv:
                v["monetization_likelihood"] = monet
            card = {
                "channel_id": cid,
                "subs": subs,
                "channel_age_months": ch_age_months,
                "avg_duration_seconds": avg_duration,
                "avg_duration_readable": seconds_to_readable(avg_duration),
                "sample_count": sample_count,
                "avg_views_sample": int(avg_views_sample),
                "highest_virality": highest_virality,
                "median_virality": median_virality,
                "monetization_likelihood": monet,
                "sample_videos": sorted(sv, key=lambda x: x["views"], reverse=True)
            }
            if min_channel_subs and card["subs"] < min_channel_subs:
                continue
            if only_shorts and card["avg_duration_seconds"] >= 60:
                continue
            channel_cards.append(card)

        # Rank by highest virality desc
        channel_cards = sorted(channel_cards, key=lambda x: x["highest_virality"], reverse=True)

        # Auto-save CSV (one file that includes all sample rows)
        saved_rows_for_db = []
        for c in channel_cards:
            for sv in c["sample_videos"]:
                saved_rows_for_db.append({
                    "keyword": sv["keyword"],
                    "video_id": sv["video_id"],
                    "title": sv["title"],
                    "channel_id": sv["channel_id"],
                    "channel_subs": sv.get("channel_subs") or 0,
                    "views": sv["views"],
                    "likes": sv["likes"],
                    "comments": sv["comments"],
                    "duration_seconds": sv["duration_seconds"],
                    "published_at": sv.get("published_at"),
                    "virality": sv["virality"],
                    "monetization_likelihood": sv["monetization_likelihood"]
                })
        csv_path = None
        if auto_save_csv and saved_rows_for_db:
            ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
            fname = f"viral_scope_run_{ts}_{uuid.uuid4().hex[:6]}.csv"
            keys = list(saved_rows_for_db[0].keys())
            with open(fname, "w", newline='', encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=keys)
                writer.writeheader()
                writer.writerows(saved_rows_for_db)
            csv_path = fname
            st.success(f"CSV saved: {csv_path}")

        # Save to DB
        if save_to_db and saved_rows_for_db:
            run_id = uuid.uuid4().hex
            save_run_to_db(run_id, now, days, keywords, note, saved_rows_for_db)
            st.success("Run saved to local DB for trends")

        # Display results as cards
        st.markdown("### Results")
        cols = st.columns(2)
        for idx, c in enumerate(channel_cards):
            with cols[idx % 2]:
                st.markdown(f"<div class='card'><b>{c['channel_id']}</b>", unsafe_allow_html=True)
                st.markdown(f"<div class='small'>Subscribers: {c['subs']} • Age: {c['channel_age_months'] or 'N/A'} mo</div>", unsafe_allow_html=True)
                st.markdown(f"<div style='margin-top:6px'><span class='pill'>Virality {c['highest_virality']}</span><span class='pill'>Monet {c['monetization_likelihood']}%</span></div>", unsafe_allow_html=True)
                st.markdown(f"<div class='small' style='margin-top:6px'>Avg duration: <b>{c['avg_duration_readable']}</b> • Avg views: <b>{c['avg_views_sample']}</b></div>", unsafe_allow_html=True)
                st.markdown("<div style='margin-top:8px'><b>Top videos</b></div>", unsafe_allow_html=True)
                for sv in c['sample_videos'][:4]:
                    st.markdown(f"<div class='small'><a href='{sv['url']}' target='_blank'>{sv['title']}</a> — {sv['views']} • {sv['duration_readable']} • virality {sv['virality']}</div>", unsafe_allow_html=True)
                st.markdown("</div>", unsafe_allow_html=True)

        # Optional raw table
        if show_raw:
            st.markdown("---")
            df_raw = pd.DataFrame(saved_rows_for_db)
            if not df_raw.empty:
                st.dataframe(df_raw.head(1000))

        status.text("Done.")
        prog.empty()

    except Exception as e:
        st.error(f"Error: {e}")
        prog.empty()
        status.empty()

# -------------------------
# Trends Dashboard
# -------------------------
st.markdown("---")
st.markdown("## Trends Dashboard")
runs_df = load_runs_summary()
if runs_df.empty:
    st.info("No runs saved yet. Run the scanner and enable 'Save run to local DB' to build history.")
else:
    st.dataframe(runs_df)
    conn = sqlite3.connect(DB_FILE)
    channel_list = pd.read_sql_query("SELECT DISTINCT channel_id FROM video_samples", conn).channel_id.tolist()
    video_list_df = pd.read_sql_query("SELECT DISTINCT video_id, title FROM video_samples", conn)
    conn.close()

    sel_channel = st.selectbox("Select channel for trend", options=[""] + channel_list)
    sel_video = st.selectbox("Or select video for trend", options=[""] + video_list_df.video_id.tolist())

    if sel_channel:
        df_ch = load_samples_for_channel(sel_channel)
        if df_ch.empty:
            st.warning("No data for this channel.")
        else:
            df_ch['saved_at'] = pd.to_datetime(df_ch['saved_at'])
            agg = df_ch.groupby('saved_at').agg({'views':'sum','virality':'mean'}).reset_index().sort_values('saved_at')
            agg = agg.set_index('saved_at')
            st.line_chart(agg)
            st.table(agg.tail(20).assign(views=lambda x: x['views'].astype(int), virality=lambda x: x['virality'].round(1)))

    if sel_video:
        df_v = load_samples_for_video(sel_video)
        if df_v.empty:
            st.warning("No data for this video.")
        else:
            df_v['saved_at'] = pd.to_datetime(df_v['saved_at'])
            df_v = df_v.sort_values('saved_at')
            df_v = df_v.set_index('saved_at')
            st.line_chart(df_v[['views','virality']])
            st.table(df_v[['views','virality']].tail(20).assign(views=lambda x: x['views'].astype(int), virality=lambda x: x['virality'].round(1)))

st.markdown("Tip: run the crawler periodically (daily/weekly) to see real trends.")
