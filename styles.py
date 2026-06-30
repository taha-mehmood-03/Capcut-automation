
CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800;900&family=JetBrains+Mono:wght@400;500&display=swap');

*, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
* { font-family: 'Inter', sans-serif; }

.stApp { background: #060a12 !important; }

/* ── Scrollbar ── */
::-webkit-scrollbar { width: 6px; }
::-webkit-scrollbar-track { background: #0d1117; }
::-webkit-scrollbar-thumb { background: #1e2d45; border-radius: 999px; }
::-webkit-scrollbar-thumb:hover { background: #2563eb; }

/* ── Sidebar ── */
[data-testid="stSidebar"] {
    background: linear-gradient(180deg, #0a0f1e 0%, #0d1420 100%) !important;
    border-right: 1px solid rgba(37,99,235,0.15) !important;
}
[data-testid="stSidebar"] * { color: #94a3b8 !important; }

.sidebar-brand {
    display: flex; align-items: center; gap: 12px;
    padding: 1rem 0 1.2rem;
    border-bottom: 1px solid rgba(37,99,235,0.15);
    margin-bottom: 1.2rem;
}
.sidebar-brand .icon {
    font-size: 2rem; width: 44px; height: 44px;
    display: flex; align-items: center; justify-content: center;
    background: linear-gradient(135deg, #1d4ed8, #7c3aed);
    border-radius: 10px;
}
.sidebar-brand .name { font-size: 1.05rem; font-weight: 700; color: #e2e8f0 !important; line-height: 1.2; }
.sidebar-brand .sub  { font-size: 0.7rem; color: #4b5a78 !important; text-transform: uppercase; letter-spacing: .1em; }

.sidebar-section { font-size: .7rem; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; color: #334155 !important; margin: 1.2rem 0 .6rem; }

.status-pill {
    display: inline-flex; align-items: center; gap: 6px;
    padding: .35rem .8rem; border-radius: 999px; font-size: .78rem; font-weight: 600;
}
.status-pill.ok   { background: rgba(52,211,153,.1); color: #34d399 !important; border: 1px solid rgba(52,211,153,.25); }
.status-pill.off  { background: rgba(248,113,113,.1); color: #f87171 !important; border: 1px solid rgba(248,113,113,.25); }
.status-pill .dot { width: 6px; height: 6px; border-radius: 50%; }
.status-pill.ok  .dot { background: #34d399; box-shadow: 0 0 6px #34d399; animation: pulse 2s infinite; }
.status-pill.off .dot { background: #f87171; }
@keyframes pulse { 0%,100%{opacity:1}50%{opacity:.4} }

.stat-row { display: flex; justify-content: space-between; align-items: center; padding: .5rem 0; border-bottom: 1px solid rgba(255,255,255,.04); }
.stat-row .label { font-size: .78rem; color: #475569 !important; }
.stat-row .value { font-size: .82rem; font-weight: 600; color: #94a3b8 !important; font-family: 'JetBrains Mono', monospace; }

/* ── Hero ── */
.hero {
    background: linear-gradient(135deg, #0d1829 0%, #0f2040 50%, #0a1628 100%);
    border: 1px solid rgba(37,99,235,.2);
    border-radius: 24px; padding: 2.8rem 3rem; margin-bottom: 2rem;
    position: relative; overflow: hidden;
}
.hero::before {
    content: ''; position: absolute; top: -60px; right: -60px;
    width: 350px; height: 350px;
    background: radial-gradient(circle, rgba(37,99,235,.15) 0%, transparent 65%);
    pointer-events: none;
}
.hero::after {
    content: ''; position: absolute; bottom: -40px; left: 20%;
    width: 250px; height: 250px;
    background: radial-gradient(circle, rgba(124,58,237,.08) 0%, transparent 65%);
    pointer-events: none;
}
.hero-badge {
    display: inline-flex; align-items: center; gap: 6px;
    background: rgba(37,99,235,.12); border: 1px solid rgba(37,99,235,.3);
    color: #60a5fa; font-size: .72rem; font-weight: 700; text-transform: uppercase; letter-spacing: .1em;
    padding: .3rem .8rem; border-radius: 999px; margin-bottom: 1rem;
}
.hero h1 {
    font-size: 2.6rem; font-weight: 900; line-height: 1.1; margin-bottom: .6rem;
    background: linear-gradient(90deg, #ffffff 0%, #93c5fd 60%, #a78bfa 100%);
    -webkit-background-clip: text; -webkit-text-fill-color: transparent;
}
.hero p { color: #64748b; font-size: .95rem; max-width: 600px; line-height: 1.6; }

/* ── Tabs ── */
.stTabs [data-baseweb="tab-list"] {
    background: rgba(15,19,32,.8) !important;
    border: 1px solid rgba(37,99,235,.15) !important;
    border-radius: 14px !important; padding: 5px !important; gap: 4px !important;
    backdrop-filter: blur(10px);
}
.stTabs [data-baseweb="tab"] {
    background: transparent !important; color: #475569 !important;
    border-radius: 10px !important; font-weight: 500 !important;
    font-size: .88rem !important; padding: .55rem 1.2rem !important;
    transition: all .2s !important;
}
.stTabs [aria-selected="true"] {
    background: linear-gradient(135deg, #1d4ed8, #2563eb) !important;
    color: #fff !important; box-shadow: 0 4px 15px rgba(37,99,235,.35) !important;
}

/* ── KPI Cards ── */
.kpi-grid { display: grid; grid-template-columns: repeat(4,1fr); gap: 1rem; margin: 1.2rem 0; }
.kpi-card {
    background: rgba(15,19,32,.9);
    border: 1px solid rgba(30,45,69,.8);
    border-radius: 18px; padding: 1.4rem 1.5rem;
    text-align: center; position: relative; overflow: hidden;
    transition: all .25s; cursor: default;
    backdrop-filter: blur(8px);
}
.kpi-card::before {
    content: ''; position: absolute; top: 0; left: 0; right: 0; height: 2px;
    border-radius: 18px 18px 0 0;
}
.kpi-card.blue::before  { background: linear-gradient(90deg,#2563eb,#60a5fa); }
.kpi-card.green::before { background: linear-gradient(90deg,#059669,#34d399); }
.kpi-card.amber::before { background: linear-gradient(90deg,#d97706,#fbbf24); }
.kpi-card.purple::before{ background: linear-gradient(90deg,#7c3aed,#a78bfa); }
.kpi-card:hover { transform: translateY(-3px); border-color: rgba(37,99,235,.3); box-shadow: 0 12px 30px rgba(0,0,0,.3); }
.kpi-icon { font-size: 1.5rem; margin-bottom: .4rem; display: block; }
.kpi-num  { font-size: 2rem; font-weight: 800; color: #fff; line-height: 1.1; font-variant-numeric: tabular-nums; }
.kpi-label{ font-size: .7rem; color: #334155; text-transform: uppercase; letter-spacing: .1em; margin-top: .4rem; font-weight: 600; }
.kpi-card.blue   .kpi-num { color: #60a5fa; }
.kpi-card.green  .kpi-num { color: #34d399; }
.kpi-card.amber  .kpi-num { color: #fbbf24; }
.kpi-card.purple .kpi-num { color: #a78bfa; }

/* ── Phase Cards ── */
.phase-wrap { display: flex; flex-direction: column; gap: .75rem; margin: 1rem 0; }
.phase-card {
    background: rgba(15,19,32,.9);
    border: 1px solid rgba(30,45,69,.7);
    border-radius: 14px; padding: 1.1rem 1.4rem;
    display: flex; align-items: center; gap: 1rem;
    transition: border-color .2s;
}
.phase-card:hover { border-color: rgba(37,99,235,.35); }
.phase-card.voice { border-left: 3px solid #7c3aed; }
.phase-card.image { border-left: 3px solid #2563eb; }
.phase-num {
    min-width: 36px; height: 36px; border-radius: 10px;
    display: flex; align-items: center; justify-content: center;
    font-size: .8rem; font-weight: 800; color: #fff;
}
.phase-card.voice .phase-num { background: linear-gradient(135deg,#6d28d9,#7c3aed); }
.phase-card.image .phase-num { background: linear-gradient(135deg,#1d4ed8,#2563eb); }
.phase-title { font-size: .92rem; font-weight: 700; color: #e2e8f0; margin-bottom: .15rem; }
.phase-desc  { font-size: .78rem; color: #475569; }

/* ── Progress ── */
.progress-wrap { margin: .6rem 0; }
.progress-label { display: flex; justify-content: space-between; margin-bottom: .4rem; }
.progress-label span { font-size: .78rem; color: #64748b; font-weight: 500; }
.progress-label .pct { color: #60a5fa; font-family: 'JetBrains Mono', monospace; font-size: .76rem; }
div[data-testid="stProgress"] > div > div { border-radius: 999px !important; }
div[data-testid="stProgress"] { border-radius: 999px !important; background: rgba(30,45,69,.5) !important; }

/* ── Log Box ── */
.log-box {
    background: #050810; color: #64748b;
    font-family: 'JetBrains Mono', monospace;
    font-size: .73rem; padding: 1.2rem 1.4rem; border-radius: 14px;
    max-height: 380px; overflow-y: auto;
    white-space: pre-wrap; line-height: 1.7;
    border: 1px solid rgba(30,45,69,.6);
}
.log-box .err  { color: #f87171; }
.log-box .warn { color: #fbbf24; }
.log-box .ok   { color: #34d399; }
.log-box .info { color: #60a5fa; }
.log-header {
    display: flex; align-items: center; justify-content: space-between;
    margin-bottom: .6rem;
}
.log-title { font-size: .8rem; font-weight: 700; color: #475569; text-transform: uppercase; letter-spacing: .1em; }
.live-dot  { display: inline-flex; align-items: center; gap: 5px; font-size: .72rem; color: #34d399; }
.live-dot::before { content:''; width:6px; height:6px; background:#34d399; border-radius:50%; box-shadow:0 0 8px #34d399; animation:pulse 1.5s infinite; display:block; }

/* ── Buttons ── */
.stButton > button {
    background: linear-gradient(135deg,#1d4ed8,#2563eb) !important;
    color: #fff !important; border: none !important;
    border-radius: 12px !important; font-weight: 700 !important;
    font-size: .88rem !important;
    padding: .65rem 1.5rem !important;
    transition: all .25s !important; letter-spacing: .01em !important;
}
.stButton > button:hover { transform: translateY(-2px) !important; box-shadow: 0 10px 25px rgba(37,99,235,.4) !important; }
.stButton > button:active { transform: translateY(0) !important; }

/* ── Inputs ── */
.stTextInput > div > div > input,
.stSelectbox > div > div {
    background: rgba(15,19,32,.9) !important;
    border: 1px solid rgba(30,45,69,.8) !important;
    color: #e2e8f0 !important; border-radius: 10px !important;
    transition: border-color .2s !important;
}
.stTextInput > div > div > input:focus { border-color: #2563eb !important; box-shadow: 0 0 0 3px rgba(37,99,235,.15) !important; }

/* ── File Uploader ── */
[data-testid="stFileUploader"] {
    background: rgba(15,19,32,.6) !important;
    border: 1.5px dashed rgba(37,99,235,.3) !important;
    border-radius: 14px !important; padding: .5rem !important;
    transition: border-color .2s !important;
}
[data-testid="stFileUploader"]:hover { border-color: rgba(37,99,235,.6) !important; }

/* ── Audio player ── */
audio { border-radius: 10px; width: 100%; margin: .4rem 0; }
.audio-item {
    background: rgba(15,19,32,.6); border: 1px solid rgba(30,45,69,.6);
    border-radius: 14px; padding: 1rem 1.2rem; margin-bottom: .75rem;
    transition: border-color .2s;
}
.audio-item:hover { border-color: rgba(124,58,237,.35); }
.audio-name { font-size: .88rem; font-weight: 600; color: #e2e8f0; margin-bottom: .2rem; }
.audio-meta { font-size: .72rem; color: #334155; font-family: 'JetBrains Mono', monospace; }

/* ── Image gallery ── */
.img-thumb {
    border-radius: 12px; overflow: hidden;
    border: 1px solid rgba(30,45,69,.6);
    transition: all .25s;
}
.img-thumb:hover { border-color: rgba(37,99,235,.5); transform: scale(1.02); box-shadow: 0 10px 30px rgba(0,0,0,.4); }

/* ── Empty state ── */
.empty-state {
    text-align: center; padding: 3.5rem 2rem;
    color: #334155;
}
.empty-state .emoji { font-size: 3rem; margin-bottom: 1rem; display: block; }
.empty-state h3 { color: #475569; font-size: 1.05rem; margin-bottom: .4rem; }
.empty-state p  { font-size: .82rem; color: #334155; }

/* ── Section header ── */
.section-header {
    display: flex; align-items: center; gap: 10px;
    margin: 1.8rem 0 1rem;
}
.section-header .line { flex: 1; height: 1px; background: rgba(30,45,69,.7); }
.section-header span { font-size: .75rem; font-weight: 700; text-transform: uppercase; letter-spacing: .12em; color: #334155; white-space: nowrap; }

/* ── Info / warning ── */
.stAlert { border-radius: 12px !important; }
[data-testid="stNotification"] { border-radius: 12px !important; }

/* ── Radio ── */
.stRadio > div { gap: .6rem !important; }
.stRadio label { color: #94a3b8 !important; }

/* ── Labels / captions ── */
label { color: #4b5a78 !important; font-size: .8rem !important; font-weight: 500 !important; }
.stCaption, .stCaption p { color: #334155 !important; font-size: .76rem !important; }
h2, h3 { color: #e2e8f0 !important; }
p, .stMarkdown p { color: #64748b; line-height: 1.6; }
</style>
"""
