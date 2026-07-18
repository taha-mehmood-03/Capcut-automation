# styles.py - Unified Premium CSS Stylesheet for Streamlit Dashboard

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800;900&family=Fira+Code:wght@400;500&family=JetBrains+Mono:wght@400;500&display=swap');

/* Core resets & base fonts */
* {
    font-family: 'Outfit', sans-serif;
    box-sizing: border-box;
}

.stApp {
    background: #07090e !important;
}

/* Custom Scrollbar */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: #07090e; }
::-webkit-scrollbar-thumb { background: #1e293b; border-radius: 999px; }
::-webkit-scrollbar-thumb:hover { background: #10b981; }

/* ─── SIDEBAR ──────────────────────────────────────────────── */
[data-testid="stSidebar"] {
    background: #080b11 !important;
    border-right: 1px solid rgba(255, 255, 255, 0.04);
}
[data-testid="stSidebar"] * { color: #94a3b8 !important; }
[data-testid="stSidebar"] label { color: #cbd5e1 !important; }

/* Sidebar Brand Logo Block */
.sidebar-brand {
    text-align: center;
    padding: 1.8rem 0.5rem 1.4rem;
    background: linear-gradient(180deg, rgba(16,185,129,0.07) 0%, transparent 100%);
    border-radius: 14px;
    margin: 0.8rem 0 1.4rem;
    border: 1px solid rgba(16,185,129,0.1);
}
.sidebar-brand-icon {
    font-size: 2.4rem;
    color: #10b981 !important;
    margin-bottom: 0.5rem;
    filter: drop-shadow(0 0 12px rgba(16,185,129,0.4));
    line-height: 1;
}
.sidebar-brand-name {
    font-weight: 800;
    font-size: 1.2rem;
    letter-spacing: 0.1em;
    background: linear-gradient(90deg, #10b981, #34d399);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.sidebar-brand-sub {
    font-size: 0.68rem;
    color: #475569 !important;
    text-transform: uppercase;
    letter-spacing: 0.14em;
    margin-top: 0.2rem;
}

/* Sidebar Section Title */
.sidebar-section-title {
    font-size: 0.72rem;
    font-weight: 700;
    color: #64748b !important;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    display: flex;
    align-items: center;
    gap: 6px;
}
.sidebar-section-title i {
    color: #10b981 !important;
    font-size: 0.8rem;
}

/* Sidebar Stat Rows */
.sidebar-stat-row {
    display: flex;
    justify-content: space-between;
    align-items: center;
    padding: 0.55rem 0;
    border-bottom: 1px solid rgba(255, 255, 255, 0.03);
}
.sidebar-stat-label {
    font-size: 0.78rem;
    color: #4b5668 !important;
    font-weight: 500;
    display: flex;
    align-items: center;
    gap: 7px;
}
.sidebar-icon {
    color: #10b981 !important;
    font-size: 0.8rem;
    width: 14px;
    text-align: center;
}
.sidebar-stat-value {
    font-size: 0.78rem;
    font-weight: 600;
    color: #e2e8f0 !important;
    font-family: 'JetBrains Mono', monospace;
}

/* Glowing Badges & Pills */
.badge {
    display: inline-flex;
    align-items: center;
    padding: 0.25rem 0.6rem;
    border-radius: 999px;
    font-size: 0.68rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
}
.badge.ok {
    background: rgba(16, 185, 129, 0.1);
    color: #10b981;
    border: 1px solid rgba(16, 185, 129, 0.2);
    box-shadow: 0 0 10px rgba(16, 185, 129, 0.08);
}
.badge.off {
    background: rgba(239, 68, 68, 0.1);
    color: #f87171;
    border: 1px solid rgba(239, 68, 68, 0.2);
}
.badge.warn {
    background: rgba(245, 158, 11, 0.1);
    color: #fbbf24;
    border: 1px solid rgba(245, 158, 11, 0.2);
}

/* Custom Hero Section */
.hero-container {
    background: linear-gradient(135deg, #090e17 0%, #08382c 50%, #031410 100%);
    background-size: 200% 200%;
    animation: gradientShift 15s ease infinite, fadeSlideUp 0.8s ease-out;
    border: 1px solid rgba(16, 185, 129, 0.15);
    border-radius: 20px;
    padding: 2.5rem 3rem;
    margin-bottom: 2rem;
    box-shadow: 0 10px 40px rgba(3, 20, 16, 0.4);
    position: relative;
    overflow: hidden;
}
@keyframes gradientShift {
    0% { background-position: 0% 50%; }
    50% { background-position: 100% 50%; }
    100% { background-position: 0% 50%; }
}
@keyframes fadeSlideUp {
    0% { opacity: 0; transform: translateY(15px); }
    100% { opacity: 1; transform: translateY(0); }
}
.hero-pattern {
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0; bottom: 0;
    background-image: radial-gradient(rgba(16, 185, 129, 0.06) 1.5px, transparent 1.5px);
    background-size: 24px 24px;
    pointer-events: none;
}
.hero-badge {
    display: inline-flex;
    align-items: center;
    background: rgba(16, 185, 129, 0.1);
    border: 1px solid rgba(16, 185, 129, 0.2);
    color: #34d399;
    font-size: 0.72rem;
    font-weight: 700;
    letter-spacing: 0.12em;
    padding: 0.35rem 0.8rem;
    border-radius: 999px;
    margin-bottom: 1rem;
    box-shadow: 0 0 12px rgba(16, 185, 129, 0.1);
}
.hero-title {
    font-size: 2.8rem;
    font-weight: 800;
    margin: 0;
    /* Do NOT use -webkit-text-fill-color here — it bleeds into child <i> icons */
    color: #ffffff;
    display: flex;
    align-items: center;
    gap: 0.6rem;
}
.hero-title .hero-title-icon {
    color: #10b981;
    filter: drop-shadow(0 0 14px rgba(16,185,129,0.55));
    font-size: 2.4rem;
    flex-shrink: 0;
}
.hero-title .hero-title-text {
    background: linear-gradient(90deg, #ffffff 20%, #34d399 75%, #10b981 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
}
.hero-subtitle {
    margin: 0.8rem 0 0;
    color: #7a93b0;
    font-size: 1rem;
    line-height: 1.6;
    max-width: 640px;
}

/* Glassmorphic KPI Grid & Cards */
.kpi-card {
    background: rgba(15, 23, 42, 0.45);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 16px;
    padding: 1.4rem 1.6rem;
    text-align: center;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.2);
    position: relative;
    overflow: hidden;
    animation: fadeSlideUp 0.6s ease-out;
}
.kpi-card::before {
    content: '';
    position: absolute;
    top: 0; left: 0; right: 0; height: 3px;
    border-radius: 16px 16px 0 0;
}
.kpi-card.blue::before  { background: linear-gradient(90deg, #3b82f6, #60a5fa); }
.kpi-card.green::before { background: linear-gradient(90deg, #10b981, #34d399); }
.kpi-card.amber::before { background: linear-gradient(90deg, #f59e0b, #fbbf24); }
.kpi-card.purple::before{ background: linear-gradient(90deg, #8b5cf6, #c084fc); }

.kpi-card:hover {
    transform: translateY(-4px);
    border-color: rgba(255, 255, 255, 0.1);
    box-shadow: 0 10px 25px rgba(0, 0, 0, 0.4);
}
.kpi-card.blue:hover { border-color: rgba(59, 130, 246, 0.35); }
.kpi-card.green:hover { border-color: rgba(16, 185, 129, 0.35); }
.kpi-card.amber:hover { border-color: rgba(245, 158, 11, 0.35); }
.kpi-card.purple:hover { border-color: rgba(139, 92, 246, 0.35); }

.kpi-num {
    font-size: 2rem;
    font-weight: 800;
    line-height: 1.1;
    margin-top: 0.15rem;
}
.kpi-icon {
    font-size: 1.4rem;
    margin-bottom: 0.3rem;
    opacity: 0.85;
}
.kpi-card.blue .kpi-icon  { color: #60a5fa; }
.kpi-card.green .kpi-icon { color: #34d399; }
.kpi-card.amber .kpi-icon { color: #fbbf24; }
.kpi-card.purple .kpi-icon{ color: #c084fc; }

/* Per-color number tints */
.kpi-card.blue .kpi-num   { color: #60a5fa; }
.kpi-card.green .kpi-num  { color: #34d399; }
.kpi-card.amber .kpi-num  { color: #fbbf24; }
.kpi-card.purple .kpi-num { color: #c084fc; }

.kpi-label {
    font-size: 0.7rem;
    color: #475569;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    margin-top: 0.4rem;
    font-weight: 700;
}

/* Custom Tabs Active Polish */
.stTabs [data-baseweb="tab-list"] {
    background: rgba(15, 23, 42, 0.5) !important;
    border-radius: 14px !important;
    padding: 6px !important;
    gap: 8px !important;
    border: 1px solid rgba(255, 255, 255, 0.05) !important;
}
.stTabs [data-baseweb="tab"] {
    background: transparent !important;
    color: #64748b !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    padding: 0.6rem 1.2rem !important;
    transition: all 0.2s ease !important;
}
.stTabs [data-baseweb="tab"]:hover {
    color: #e2e8f0 !important;
    background: rgba(255, 255, 255, 0.03) !important;
}
.stTabs [aria-selected="true"] {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.15), rgba(16, 185, 129, 0.05)) !important;
    color: #34d399 !important;
    border: 1px solid rgba(16, 185, 129, 0.25) !important;
    box-shadow: 0 4px 12px rgba(16, 185, 129, 0.08) !important;
}

/* Premium Card Previews for parsed list items */
.preview-card {
    background: linear-gradient(135deg, rgba(15, 23, 42, 0.45) 0%, rgba(9, 13, 22, 0.55) 100%);
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-left: 3.5px solid #10b981;
    border-radius: 12px;
    padding: 1.1rem 1.3rem;
    margin-bottom: 0.8rem;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    box-shadow: 0 4px 15px rgba(0, 0, 0, 0.2);
}
.preview-card.prompt-card {
    border-left-color: #3b82f6;
}
.preview-card:hover {
    transform: translateY(-3px) translateX(2px);
    border-color: rgba(255, 255, 255, 0.1);
    background: linear-gradient(135deg, rgba(15, 23, 42, 0.6) 0%, rgba(9, 13, 22, 0.7) 100%);
    box-shadow: 0 8px 25px rgba(0, 0, 0, 0.4);
}
.preview-card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.5rem;
}
.preview-card-title {
    font-weight: 700;
    font-size: 0.95rem;
    color: #f1f5f9;
}
.preview-card-meta {
    font-size: 0.72rem;
    color: #10b981;
    font-weight: 700;
    text-transform: uppercase;
    background: rgba(16, 185, 129, 0.08);
    padding: 0.15rem 0.4rem;
    border-radius: 4px;
    border: 1px solid rgba(16, 185, 129, 0.15);
}
.preview-card.prompt-card .preview-card-meta {
    color: #3b82f6;
    background: rgba(59, 130, 246, 0.08);
    border-color: rgba(59, 130, 246, 0.15);
}
.preview-card-text {
    font-size: 0.85rem;
    color: #94a3b8;
    line-height: 1.5;
}

/* Custom Phase Cards (Tab 2) */
.phase-card {
    background: rgba(15, 23, 42, 0.45);
    border: 1px solid rgba(255, 255, 255, 0.06);
    border-left: 4px solid #10b981;
    border-radius: 12px;
    padding: 1.2rem 1.5rem;
    margin-bottom: 1rem;
    transition: all 0.2s ease;
}
.phase-card:hover {
    transform: translateX(4px);
    background: rgba(15, 23, 42, 0.65);
    border-color: rgba(255, 255, 255, 0.1);
}
.phase-card.voice { border-left-color: #8b5cf6; }
.phase-card.capcut { border-left-color: #3b82f6; }
.phase-card .phase-title { color: #f1f5f9; font-size: 1.05rem; font-weight: 700; display:flex; align-items:center; gap:8px; }
.phase-card .phase-title i { font-size: 1rem; color: #10b981; }
.phase-card.voice .phase-title i { color: #a78bfa; }
.phase-card.capcut .phase-title i { color: #60a5fa; }
.phase-card .phase-desc { color: #94a3b8; font-size: 0.88rem; display: block; margin-top: 0.3rem; }
.phase-card .phase-desc code { background: rgba(255,255,255,0.05); padding: 0.1rem 0.4rem; border-radius: 4px; font-family: 'JetBrains Mono', monospace; font-size: 0.8rem; color: #34d399; }

/* OS-X / macOS Style Terminal Emulator wrapper */
.terminal-window {
    background: #090d16;
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    box-shadow: 0 15px 40px rgba(0, 0, 0, 0.5);
    margin-top: 1rem;
    overflow: hidden;
    animation: fadeSlideUp 0.8s ease-out;
}
.terminal-titlebar {
    background: #111827;
    padding: 0.6rem 1rem;
    display: flex;
    align-items: center;
    border-bottom: 1px solid rgba(255, 255, 255, 0.04);
}
.terminal-dots {
    display: flex;
    gap: 6px;
}
.terminal-dot {
    width: 11px;
    height: 11px;
    border-radius: 50%;
}
.terminal-dot.red { background: #ef4444; }
.terminal-dot.yellow { background: #f59e0b; }
.terminal-dot.green { background: #10b981; }
.terminal-title {
    flex-grow: 1;
    text-align: center;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.72rem;
    color: #64748b;
    margin-right: 33px; /* balance offset of dots width */
}
.terminal-log-container {
    background: #05070c;
    padding: 1.2rem 1.5rem;
    max-height: 400px;
    overflow-y: auto;
    white-space: pre-wrap;
    line-height: 1.65;
    box-shadow: inset 0 0 20px rgba(0, 0, 0, 0.9);
}

/* Custom terminal output lines styles */
.log-box {
    font-family: 'Fira Code', 'JetBrains Mono', monospace;
    font-size: 0.78rem;
    color: #34d399;
}
.log-box .err { color: #f87171; font-weight: 500; }
.log-box .warn { color: #fbbf24; font-weight: 500; }
.log-box .ok { color: #34d399; font-weight: 500; }
.log-box .info { color: #60a5fa; font-weight: 500; }

.log-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 0.3rem;
}
.log-title {
    font-size: 0.8rem;
    font-weight: 700;
    color: #cbd5e1;
    text-transform: uppercase;
    letter-spacing: 0.1em;
}
.live-dot {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 0.75rem;
    color: #34d399;
    font-weight: 600;
}
.live-dot::before {
    content: '';
    width: 6px;
    height: 6px;
    background: #34d399;
    border-radius: 50%;
    box-shadow: 0 0 8px #34d399;
    animation: livePulse 1.5s infinite;
}
@keyframes livePulse {
    0% { opacity: 0.3; }
    50% { opacity: 1; }
    100% { opacity: 0.3; }
}

/* File Uploader override styling */
[data-testid="stFileUploader"] {
    background: rgba(15, 23, 42, 0.3) !important;
    border: 2px dashed rgba(16, 185, 129, 0.15) !important;
    border-radius: 12px !important;
    padding: 1.5rem !important;
    transition: all 0.3s ease !important;
}
[data-testid="stFileUploader"]:hover {
    border-color: rgba(16, 185, 129, 0.4) !important;
    background: rgba(16, 185, 129, 0.02) !important;
}

/* Interactive Image Zoom/Gallery override */
div[data-testid="element-container"] img {
    transition: transform 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    border-radius: 10px;
    border: 1px solid rgba(255, 255, 255, 0.05);
}
div[data-testid="element-container"] img:hover {
    transform: scale(1.05);
    border-color: rgba(16, 185, 129, 0.3);
    box-shadow: 0 10px 25px rgba(0, 0, 0, 0.5);
}

/* Empty State Card */
.empty-state-card {
    text-align: center;
    padding: 3.5rem 2rem;
    background: rgba(15, 23, 42, 0.2);
    border: 2px dashed rgba(255, 255, 255, 0.06);
    border-radius: 16px;
    margin: 2rem 0;
}
.empty-state-emoji, .empty-state-icon {
    font-size: 3rem;
    margin-bottom: 1.2rem;
    color: #10b981;
    filter: drop-shadow(0 0 15px rgba(16, 185, 129, 0.25));
}
.empty-state-title {
    font-size: 1.25rem;
    font-weight: 600;
    color: #f1f5f9;
    margin-bottom: 0.5rem;
}
.empty-state-subtitle {
    font-size: 0.92rem;
    color: #64748b;
    max-width: 440px;
    margin: 0 auto;
}

/* Alert Cards */
.alert-card {
    background: rgba(59, 130, 246, 0.08) !important;
    border: 1px solid rgba(59, 130, 246, 0.2) !important;
    border-radius: 10px;
    padding: 0.8rem 1.2rem;
    color: #cbd5e1;
    font-size: 0.9rem;
    margin-bottom: 1rem;
    display: flex;
    align-items: center;
    gap: 10px;
}
.alert-card i {
    font-size: 1.1rem;
    color: #3b82f6;
}
.alert-card.success {
    background: rgba(16, 185, 129, 0.08) !important;
    border-color: rgba(16, 185, 129, 0.2) !important;
}
.alert-card.success i {
    color: #10b981;
}
.alert-card.paused {
    background: rgba(251, 191, 36, 0.08) !important;
    border-color: rgba(251, 191, 36, 0.25) !important;
}
.alert-card.paused i {
    color: #fbbf24;
}
.alert-card.error {
    background: rgba(248, 113, 113, 0.08) !important;
    border-color: rgba(248, 113, 113, 0.25) !important;
}
.alert-card.error i {
    color: #f87171;
}
.status-banner {
    display: flex;
    flex-direction: column;
    gap: 2px;
}
.status-banner .status-headline {
    font-weight: 600;
    font-size: 0.95rem;
}
.status-banner .status-detail {
    font-size: 0.82rem;
    color: #94a3b8;
    font-family: 'JetBrains Mono', monospace;
}

/* Standard inputs styling */
.stTextInput input, .stSelectbox [data-baseweb="select"] {
    background: #0f131a !important;
    border: 1px solid rgba(255,255,255,0.08) !important;
    color: #e2e8f0 !important;
    border-radius: 10px !important;
    font-size: 0.9rem !important;
    transition: all 0.2s ease !important;
}
.stTextInput input:focus, .stSelectbox [data-baseweb="select"]:focus {
    border-color: #10b981 !important;
    box-shadow: 0 0 0 2px rgba(16, 185, 129, 0.15) !important;
}

label {
    color: #94a3b8 !important;
    font-size: 0.85rem !important;
    font-weight: 600 !important;
}
.stDivider { 
    border-color: rgba(255,255,255,0.05) !important; 
}
h2, h3 { 
    color: #f1f5f9 !important; 
    font-weight: 700 !important; 
}
p, .stMarkdown p { 
    color: #94a3b8; 
}

/* ─── BUTTONS ──────────────────────────────────────────────── */
/* Primary — deep emerald with shimmer */
.stButton > button {
    position: relative;
    overflow: hidden;
    background: linear-gradient(135deg, #059669 0%, #10b981 50%, #0d9f6e 100%) !important;
    color: #ffffff !important;
    border: none !important;
    border-radius: 12px !important;
    font-size: 0.92rem !important;
    font-weight: 700 !important;
    letter-spacing: 0.03em !important;
    padding: 0.75rem 1.8rem !important;
    transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1) !important;
    box-shadow: 0 4px 16px rgba(16, 185, 129, 0.3), inset 0 1px 0 rgba(255,255,255,0.15) !important;
    width: 100% !important;
    text-transform: uppercase !important;
}
.stButton > button::before {
    content: '';
    position: absolute;
    top: 0; left: -100%;
    width: 100%; height: 100%;
    background: linear-gradient(90deg, transparent, rgba(255,255,255,0.12), transparent);
    transition: left 0.5s ease;
}
.stButton > button:hover {
    transform: translateY(-3px) !important;
    box-shadow: 0 10px 30px rgba(16, 185, 129, 0.45), inset 0 1px 0 rgba(255,255,255,0.2) !important;
    color: #ffffff !important;
}
.stButton > button:hover::before { left: 100%; }
.stButton > button:active {
    transform: translateY(-1px) !important;
    box-shadow: 0 4px 12px rgba(16, 185, 129, 0.3) !important;
}

/* Secondary */
.stButton > button[data-testid="stBaseButton-secondary"] {
    background: rgba(15, 23, 42, 0.6) !important;
    color: #94a3b8 !important;
    border: 1px solid rgba(255, 255, 255, 0.08) !important;
    box-shadow: none !important;
    text-transform: none !important;
    font-weight: 600 !important;
    letter-spacing: 0 !important;
}
.stButton > button[data-testid="stBaseButton-secondary"]:hover {
    background: rgba(15, 23, 42, 0.8) !important;
    border-color: rgba(16, 185, 129, 0.25) !important;
    color: #e2e8f0 !important;
    transform: translateY(-2px) !important;
    box-shadow: 0 4px 12px rgba(0,0,0,0.3) !important;
}

/* Audio Result Items */
.audio-card {
    background: rgba(15, 23, 42, 0.35);
    border: 1px solid rgba(255, 255, 255, 0.04);
    border-radius: 14px;
    padding: 1.2rem;
    margin-bottom: 0.8rem;
    display: flex;
    flex-direction: column;
    gap: 0.8rem;
    transition: all 0.2s ease;
}
.audio-card:hover {
    border-color: rgba(139, 92, 246, 0.3);
    background: rgba(15, 23, 42, 0.55);
}
.audio-card-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
}
.audio-card-title {
    font-size: 0.95rem;
    font-weight: 700;
    color: #f1f5f9;
}
.audio-card-meta {
    font-size: 0.72rem;
    color: #64748b;
    font-family: 'JetBrains Mono', monospace;
}
.audio-card audio {
    width: 100%;
    border-radius: 8px;
}

/* Stepper Stepper Style */
.stepper-container {
    display: flex;
    justify-content: space-between;
    position: relative;
    margin: 1.5rem 0;
    padding: 0 10px;
}
.stepper-line {
    position: absolute;
    top: 15px;
    left: 4%;
    right: 4%;
    height: 3px;
    background: #1e293b;
    z-index: 1;
}
.stepper-line-fill {
    position: absolute;
    top: 0;
    left: 0;
    height: 100%;
    background: linear-gradient(90deg, #10b981, #3b82f6);
    transition: width 0.5s ease;
}
.stepper-step {
    display: flex;
    flex-direction: column;
    align-items: center;
    z-index: 2;
    width: 80px;
    text-align: center;
}
.stepper-circle {
    width: 32px;
    height: 32px;
    border-radius: 50%;
    background: #0f172a;
    border: 3px solid #1e293b;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.8rem;
    font-weight: 700;
    color: #64748b;
    transition: all 0.3s ease;
}
.stepper-step.completed .stepper-circle {
    background: #10b981;
    border-color: #10b981;
    color: #ffffff;
    box-shadow: 0 0 12px rgba(16, 185, 129, 0.4);
}
.stepper-step.active .stepper-circle {
    background: #3b82f6;
    border-color: #3b82f6;
    color: #ffffff;
    box-shadow: 0 0 12px rgba(59, 130, 246, 0.4);
    animation: activeStepPulse 2s infinite;
}
@keyframes activeStepPulse {
    0% { transform: scale(1); }
    50% { transform: scale(1.08); }
    100% { transform: scale(1); }
}
.stepper-label {
    margin-top: 8px;
    font-size: 0.72rem;
    font-weight: 600;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    transition: color 0.3s ease;
}
.stepper-step.completed .stepper-label {
    color: #10b981;
}
.stepper-step.active .stepper-label {
    color: #3b82f6;
    font-weight: 700;
}

/* Custom Checkbox Cards override */
[data-testid="stCheckbox"] {
    background: rgba(15, 23, 42, 0.4) !important;
    border: 1px solid rgba(255, 255, 255, 0.05) !important;
    border-radius: 10px !important;
    padding: 0.65rem 1.1rem !important;
    margin-bottom: 0.6rem !important;
    transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1) !important;
    box-shadow: 0 4px 15px rgba(0, 0, 0, 0.15) !important;
}
[data-testid="stCheckbox"]:hover {
    border-color: rgba(16, 185, 129, 0.25) !important;
    background: rgba(15, 23, 42, 0.6) !important;
    transform: translateY(-1px);
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.25) !important;
}
[data-testid="stCheckbox"] label {
    margin-bottom: 0px !important;
    padding: 0 !important;
}
[data-testid="stCheckbox"] p {
    color: #e2e8f0 !important;
    font-weight: 500 !important;
    font-size: 0.9rem !important;
}

</style>
"""
