import sys, subprocess, json
from pathlib import Path
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import config
from core.parser import parse_input_file
from core.progress import ProgressTracker

# ── Page Configuration ──
st.set_page_config(
    page_title="Scales & Tails Studio",
    page_icon="🐍",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ── Modern CSS Design System ──
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Outfit:wght@300;400;500;600;700;800;900&family=Fira+Code:wght@400;500&display=swap');

/* Core resetting */
* { font-family: 'Outfit', sans-serif; }
.stApp { background: #07090e; }

/* Sidebar theme */
[data-testid="stSidebar"] {
    background: #0b0e14 !important;
    border-right: 1px solid rgba(255, 255, 255, 0.05);
}
[data-testid="stSidebar"] * { color: #94a3b8 !important; }
[data-testid="stSidebar"] label { color: #cbd5e1 !important; }

/* Glowing Badge */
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
    background: linear-gradient(135deg, #090e17 0%, #061f18 50%, #04120e 100%);
    background-size: 200% 200%;
    animation: gradientShift 18s ease infinite;
    border: 1px solid rgba(16, 185, 129, 0.15);
    border-radius: 20px;
    padding: 2.8rem 3rem;
    margin-bottom: 2rem;
    box-shadow: 0 10px 40px rgba(4, 30, 24, 0.4);
    position: relative;
    overflow: hidden;
}
@keyframes gradientShift {
    0% { background-position: 0% 50%; }
    50% { background-position: 100% 50%; }
    100% { background-position: 0% 50%; }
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
    background: linear-gradient(90deg, #ffffff 20%, #34d399 75%, #10b981 100%);
    -webkit-background-clip: text;
    -webkit-text-fill-color: transparent;
    filter: drop-shadow(0 2px 10px rgba(16, 185, 129, 0.1));
}
.hero-subtitle {
    margin: 0.6rem 0 0;
    color: #8fa0bc;
    font-size: 1.05rem;
    line-height: 1.5;
}

/* Glassmorphic KPI Cards */
.kpi-card {
    background: rgba(15, 23, 42, 0.45);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border: 1px solid rgba(255, 255, 255, 0.05);
    border-radius: 16px;
    padding: 1.5rem 1.8rem;
    text-align: center;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
    box-shadow: 0 4px 30px rgba(0, 0, 0, 0.2);
}
.kpi-card:hover {
    transform: translateY(-4px);
    border-color: rgba(16, 185, 129, 0.35);
    box-shadow: 0 10px 25px rgba(16, 185, 129, 0.12);
}
.kpi-num {
    font-size: 2.2rem;
    font-weight: 800;
    color: #fff;
    line-height: 1.1;
}
.kpi-label {
    font-size: 0.72rem;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.1em;
    margin-top: 0.4rem;
}
.kpi-card.blue:hover {
    border-color: rgba(59, 130, 246, 0.4);
    box-shadow: 0 10px 25px rgba(59, 130, 246, 0.12);
}
.kpi-card.green:hover {
    border-color: rgba(16, 185, 129, 0.4);
    box-shadow: 0 10px 25px rgba(16, 185, 129, 0.12);
}
.kpi-card.amber:hover {
    border-color: rgba(245, 158, 11, 0.4);
    box-shadow: 0 10px 25px rgba(245, 158, 11, 0.12);
}
.kpi-card.purple:hover {
    border-color: rgba(139, 92, 246, 0.4);
    box-shadow: 0 10px 25px rgba(139, 92, 246, 0.12);
}
.kpi-card.blue .kpi-num { color: #60a5fa; }
.kpi-card.green .kpi-num { color: #34d399; }
.kpi-card.amber .kpi-num { color: #fbbf24; }
.kpi-card.purple .kpi-num { color: #c084fc; }

/* Custom Tabs Active Polish */
.stTabs [data-baseweb="tab-list"] {
    background: rgba(15, 23, 42, 0.5);
    border-radius: 14px;
    padding: 6px;
    gap: 8px;
    border: 1px solid rgba(255, 255, 255, 0.05);
}
.stTabs [data-baseweb="tab"] {
    background: transparent !important;
    color: #64748b !important;
    border-radius: 10px !important;
    font-weight: 600;
    padding: 0.6rem 1.2rem !important;
    transition: all 0.2s ease;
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

/* Custom Phase Cards */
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
.phase-card b { color: #f1f5f9; font-size: 1.05rem; }
.phase-card span { color: #94a3b8; font-size: 0.88rem; display: block; margin-top: 0.2rem; }

/* Custom Terminal-Style Log Box */
.log-box {
    background: #05070c;
    color: #34d399;
    font-family: 'Fira Code', 'Cascadia Code', monospace;
    font-size: 0.78rem;
    padding: 1.2rem 1.5rem;
    border-radius: 12px;
    max-height: 400px;
    overflow-y: auto;
    white-space: pre-wrap;
    line-height: 1.65;
    border: 1px solid rgba(16, 185, 129, 0.15);
    box-shadow: inset 0 0 15px rgba(0, 0, 0, 0.8);
}
.log-box .err { color: #f87171; font-weight: 500; }
.log-box .warn { color: #fbbf24; font-weight: 500; }
.log-box .ok { color: #34d399; font-weight: 500; }

/* Drag and drop zone styling */
[data-testid="stFileUploader"] {
    background: rgba(15, 23, 42, 0.3);
    border: 2px dashed rgba(16, 185, 129, 0.15);
    border-radius: 12px;
    padding: 1.5rem;
    transition: all 0.3s ease;
}
[data-testid="stFileUploader"]:hover {
    border-color: rgba(16, 185, 129, 0.4);
    background: rgba(16, 185, 129, 0.02);
}

/* Interactive zoom gallery */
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

/* Empty State Styling */
.empty-state-card {
    text-align: center;
    padding: 3.5rem 2rem;
    background: rgba(15, 23, 42, 0.2);
    border: 2px dashed rgba(255, 255, 255, 0.06);
    border-radius: 16px;
    margin: 2rem 0;
}
.empty-state-emoji {
    font-size: 3rem;
    margin-bottom: 1.2rem;
    filter: drop-shadow(0 0 10px rgba(255,255,255,0.05));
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

/* Inputs & Form styling */
.stTextInput input, .stSelectbox select {
    background: #0f131a !important;
    border: 1px solid rgba(255,255,255,0.08) !important;
    color: #e2e8f0 !important;
    border-radius: 8px !important;
    font-size: 0.9rem !important;
    transition: border-color 0.2s ease !important;
}
.stTextInput input:focus, .stSelectbox select:focus {
    border-color: #10b981 !important;
}
label {
    color: #94a3b8 !important;
    font-size: 0.85rem !important;
    font-weight: 600 !important;
}
.stDivider { border-color: rgba(255,255,255,0.05) !important; }
h2, h3 { color: #f1f5f9 !important; font-weight: 700 !important; }
p, .stMarkdown p { color: #94a3b8; }

/* Custom primary buttons */
.stButton > button {
    background: linear-gradient(135deg, #10b981, #059669) !important;
    color: #fff !important;
    border: none !important;
    border-radius: 10px !important;
    font-weight: 600 !important;
    padding: 0.65rem 1.5rem !important;
    transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1) !important;
    box-shadow: 0 4px 12px rgba(16, 185, 129, 0.2) !important;
}
.stButton > button:hover {
    transform: translateY(-2px);
    box-shadow: 0 8px 20px rgba(16, 185, 129, 0.4) !important;
}
.stButton > button:active {
    transform: translateY(0);
}
</style>
""", unsafe_allow_html=True)


# ── Helper: State Initializer ──
def init():
    defaults = {
        "input_file_path": "",
        "chapters": [],
        "images": [],
        "metadata": {},
        "parsed": False,
        "run_mode": "Both",
        "submit_delay": config.FLOW_SUBMIT_DELAY,
        "download_res": config.FLOW_DOWNLOAD_RES,
    }
    for k, v in defaults.items():
        st.session_state.setdefault(k, v)
init()

def ep_root():
    ep = st.session_state.metadata.get("episode", "x")
    return config.OUTPUT_DIR / f"ep{ep}", ep

def empty_state(emoji, title, subtitle):
    st.markdown(f"""
    <div class='empty-state-card'>
        <div class='empty-state-emoji'>{emoji}</div>
        <div class='empty-state-title'>{title}</div>
        <div class='empty-state-subtitle'>{subtitle}</div>
    </div>
    """, unsafe_allow_html=True)

def custom_progress(current, total, label):
    pct = int((current / total) * 100) if total else 0
    st.markdown(f"""
    <div style='display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; margin-top: 10px;'>
        <span style='font-size: 0.88rem; font-weight: 600; color: #cbd5e1;'>{label}</span>
        <span style='font-size: 0.88rem; font-weight: 700; color: #34d399;'>{current}/{total} ({pct}%)</span>
    </div>
    """, unsafe_allow_html=True)
    st.progress(current/total if total else 0)


# ── Sidebar Brand & Options ──
with st.sidebar:
    # Visual Brand Area
    st.markdown("""
    <div style='text-align: center; padding: 1.5rem 0; background: linear-gradient(180deg, rgba(16, 185, 129, 0.08) 0%, transparent 100%); border-radius: 12px; margin-top: 1rem; margin-bottom: 1.5rem; border: 1px solid rgba(16, 185, 129, 0.1);'>
        <div style='font-size: 2.2rem; filter: drop-shadow(0 0 10px rgba(16, 185, 129, 0.4)); margin-bottom: 0.3rem;'>🐍</div>
        <div style='font-weight: 800; font-size: 1.25rem; letter-spacing: 0.05em; background: linear-gradient(90deg, #10b981, #34d399); -webkit-background-clip: text; -webkit-text-fill-color: transparent;'>SCALES & TAILS</div>
        <div style='font-size: 0.72rem; color: #64748b; text-transform: uppercase; letter-spacing: 0.12em; margin-top: 0.2rem;'>Production Studio</div>
    </div>
    """, unsafe_allow_html=True)

    key_ok = bool(config.GEMINI_API_KEYS)
    st.markdown(
        f"**API Key Status** &nbsp; <span class='badge {'ok' if key_ok else 'off'}'>"
        f"{'Connected' if key_ok else 'Missing'}</span> &nbsp; <span style='font-size:0.8rem;color:#8fa0bc;'>({len(config.GEMINI_API_KEYS)} keys)</span>",
        unsafe_allow_html=True
    )
    st.caption(f"TTS Model: `{config.GEMINI_TTS_MODEL}`")
    st.caption(f"Voice: `{config.VOICE_NAME}` (Enceladus)")
    st.caption(f"Images: Google Flow Automation")

    st.markdown("<hr style='border-color:rgba(255,255,255,0.05)'>", unsafe_allow_html=True)
    st.markdown("**Image Generation Settings**")
    
    st.session_state.download_res = st.selectbox(
        "Download Resolution", 
        ["1K", "2K"],
        index=["1K","2K"].index(st.session_state.download_res),
        help="Select standard (1K) or high resolution (2K) downloads from the Flow editor library."
    )
    
    st.session_state.submit_delay = st.slider(
        "Submit delay (seconds)", 
        2, 15,
        int(st.session_state.submit_delay),
        help="Wait time between firing prompts into the browser window to avoid server timeouts."
    )

    if st.session_state.parsed:
        st.markdown("<hr style='border-color:rgba(255,255,255,0.05)'>", unsafe_allow_html=True)
        meta = st.session_state.metadata
        st.markdown(f"**Episode:** `ep{meta.get('episode','?')}`")
        st.markdown(f"**Chapters Count:** `{len(st.session_state.chapters)}`")
        st.markdown(f"**Image Prompts:** `{len(st.session_state.images)}`")


# ── Animated Hero Section ──
st.markdown("""
<div class='hero-container'>
  <div class='hero-pattern'></div>
  <div class='hero-badge'>V2.0 PRODUCTION ENGINE</div>
  <h1 class='hero-title'>🐍 Scales & Tails</h1>
  <p class='hero-subtitle'>Automated YouTube Production Pipeline — Generates rich narration voiceovers and Google Flow scenes in parallel.</p>
</div>
""", unsafe_allow_html=True)

tab_upload, tab_run, tab_results = st.tabs(["📁  Upload & Parse File", "▶️  Run Production Pipeline", "📊  Results Gallery"])


# ── Tab 1: Upload & Parse ──
with tab_upload:
    c1, c2 = st.columns([3, 2])
    with c1:
        uploaded = st.file_uploader(
            "Master input file (.txt)", 
            type=["txt"],
            help="Drag and drop or select your formatted video package file."
        )
    with c2:
        manual = st.text_input(
            "…or absolute file path",
            value=st.session_state.input_file_path,
            placeholder=r"E:\Capcut Automation\templates\master_input.txt",
            help="Type or paste the complete absolute path to your file on disk."
        )

    if st.button("Parse Input Package", type="primary", use_container_width=True, help="Extract script chapters, video titles, and image generation prompts from your file."):
        try:
            if uploaded:
                tmp = config.PROJECT_ROOT / "templates" / "_uploaded_input.txt"
                tmp.write_text(uploaded.getvalue().decode("utf-8"), encoding="utf-8")
                path = str(tmp)
            elif manual.strip():
                path = manual.strip()
            else:
                path = None
                st.error("Please upload a file or specify a valid local file path.")
                st.toast("⚠️ Input required", icon="🚨")
            
            if path:
                ch, im, meta = parse_input_file(path)
                st.session_state.update(
                    chapters=ch, 
                    images=im, 
                    metadata=meta,
                    input_file_path=path, 
                    parsed=True
                )
                st.success(f"Parsed successfully: {len(ch)} chapters · {len(im)} image prompts · Episode {meta.get('episode','?')}")
                st.toast(f"✅ Loaded Episode {meta.get('episode','?')}", icon="🔥")
        except Exception as e:
            st.error(f"Parse error: {e}")
            st.toast("❌ Parse failed", icon="🛑")

    if st.session_state.parsed:
        meta = st.session_state.metadata
        st.markdown("<br>", unsafe_allow_html=True)
        cols = st.columns(4)
        cards = [
            ("blue",   len(st.session_state.chapters), "Chapters Loaded"),
            ("green",  len(st.session_state.images),   "Image Prompts"),
            ("purple", config.VOICE_NAME,               "Voice Voiceover"),
            ("amber",  f"ep{meta.get('episode','?')}",  "Episode Number"),
        ]
        for col, (cls, val, label) in zip(cols, cards):
            col.markdown(
                f"<div class='kpi-card {cls}'>"
                f"<div class='kpi-num'>{val}</div>"
                f"<div class='kpi-label'>{label}</div></div>",
                unsafe_allow_html=True
            )

        if meta.get("video_title"):
            st.markdown("<br>", unsafe_allow_html=True)
            st.info(f"🎬 **Active Video Title:** {meta['video_title']}")

        st.markdown("<br>", unsafe_allow_html=True)
        col1, col2 = st.columns(2)
        with col1:
            with st.expander(f"📝 Script Chapters ({len(st.session_state.chapters)})", expanded=True):
                for c in st.session_state.chapters:
                    st.markdown(f"**Chapter {c['number']} · {c['name']}**")
                    st.caption(c['text'][:220] + ("…" if len(c['text'])>220 else ""))
                    st.markdown("<hr style='margin: 0.5rem 0; border-color: rgba(255,255,255,0.03)'>", unsafe_allow_html=True)
        with col2:
            with st.expander(f"🖼️ Google Flow Image Prompts ({len(st.session_state.images)})", expanded=True):
                for im in st.session_state.images:
                    st.markdown(f"**Prompt {im['number']} · Time {im['timestamp']}**")
                    st.caption(im['prompt'][:220] + ("…" if len(im['prompt'])>220 else ""))
                    st.markdown("<hr style='margin: 0.5rem 0; border-color: rgba(255,255,255,0.03)'>", unsafe_allow_html=True)
    else:
        empty_state("📁", "No input package loaded", "Upload a master input text file or specify a file path above to parse chapters and image prompts.")


# ── Tab 2: Run Pipeline ──
with tab_run:
    if not st.session_state.parsed:
        empty_state("▶️", "Pipeline ready to launch", "You need to upload and parse an input file in the first tab before launching the pipeline.")
    else:
        root, ep = ep_root()
        progress = ProgressTracker(str(root / config.PROGRESS_FILE))
        n_ch = len(st.session_state.chapters)
        n_im = len(st.session_state.images)

        st.markdown("<br>", unsafe_allow_html=True)
        FULL = "🎬 Full video (voice → images → CapCut)"
        run_mode = st.radio(
            "What to produce",
            [FULL, "Voice only", "Images only", "CapCut only"],
            horizontal=True,
            help="Full video runs all three phases automatically: Gemini TTS voice, "
                 "Google Flow images, then assembles the CapCut project. The other "
                 "options run just one phase.",
        )
        st.session_state.run_mode = run_mode
        do_voice = run_mode in (FULL, "Voice only")
        do_img   = run_mode in (FULL, "Images only")
        do_cap   = run_mode in (FULL, "CapCut only")

        st.markdown("<br>", unsafe_allow_html=True)

        if do_voice:
            st.markdown(
                f"<div class='phase-card voice'>"
                f"<div class='phase-title'>🔊 Phase 1 — Narrative Voiceovers</div>"
                f"<div class='phase-desc'>Processes {n_ch} chapters with Google Gemini TTS (`{config.GEMINI_TTS_MODEL}`) -> saved to `output/ep{ep}/voice/`</div>"
                f"</div>", unsafe_allow_html=True
            )
        if do_img:
            st.markdown(
                f"<div class='phase-card'>"
                f"<div class='phase-title'>🎨 Phase 2 — Automated Illustration Images</div>"
                f"<div class='phase-desc'>Submits {n_im} prompts to Google Flow at {st.session_state.download_res} quality -> saved to `output/ep{ep}/images/`</div>"
                f"</div>", unsafe_allow_html=True
            )
        if do_cap:
            st.markdown(
                f"<div class='phase-card'>"
                f"<div class='phase-title'>🎬 Phase 3 — CapCut Video Assembly</div>"
                f"<div class='phase-desc'>Transcribes the voice, times each image to its spoken line, adds captions + VS cards, and writes the CapCut project `ep{ep}` (open CapCut to edit/export).</div>"
                f"</div>", unsafe_allow_html=True
            )

        # Progress stats
        st.markdown("<br>", unsafe_allow_html=True)
        ch_done = progress.chapters_done
        im_done = progress.images_done
        cap_dir = config.CAPCUT_DRAFT_DIR / f"ep{ep}"
        cap_ready = (cap_dir / "draft_content.json").exists()
        cap_dur = "—"
        if cap_ready:
            try:
                cap_dur = f"{json.loads((cap_dir/'draft_content.json').read_text(encoding='utf-8')).get('duration',0)/1e6:.0f}s"
            except Exception:
                cap_dur = "ready"
        cols = st.columns(4)
        cols[0].markdown(f"<div class='kpi-card purple'><div class='kpi-num'>{ch_done}/{n_ch}</div><div class='kpi-label'>Voice Finished</div></div>", unsafe_allow_html=True)
        cols[1].markdown(f"<div class='kpi-card blue'><div class='kpi-num'>{im_done}/{n_im}</div><div class='kpi-label'>Images Finished</div></div>", unsafe_allow_html=True)
        cols[2].markdown(f"<div class='kpi-card green'><div class='kpi-num'>{cap_dur}</div><div class='kpi-label'>CapCut Project</div></div>", unsafe_allow_html=True)

        eta = []
        if do_img and (n_im-im_done)>0: 
            eta.append(f"~{(n_im-im_done)*55//60}m images")
        if do_voice and (n_ch-ch_done)>0: 
            eta.append(f"~{(n_ch-ch_done)*20}s voice")
        cols[3].markdown(f"<div class='kpi-card amber'><div class='kpi-num'>{' · '.join(eta) if eta else 'Completed'}</div><div class='kpi-label'>ETA Estimation</div></div>", unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)
        if n_ch and do_voice: 
            custom_progress(ch_done, n_ch, "Narrative Voiceovers Generation Progress")
        if n_im and do_img: 
            custom_progress(im_done, n_im, "Google Flow Image Automation Progress")

        if progress.chapters_done or progress.images_done or progress.data.get("submitted_prompts"):
            st.markdown("<br>", unsafe_allow_html=True)
            st.info("ℹ️ Previous progress detected. Completed steps will be skipped automatically on start.")
            if st.button("🗑️ Reset Pipeline Progress Tracker", type="secondary", help="Clear the saved progress file to force regenerate all audio and image files."):
                progress.reset()
                st.success("Progress tracker successfully reset.")
                st.toast("Progress reset", icon="🗑️")
                st.rerun()

        if do_img or do_cap:
            st.markdown("<br>", unsafe_allow_html=True)
            steps = []
            if do_img:
                steps.append("**Sign into Google/Flow** in the Chrome window that opens on the first image run (it then stays logged in).")
            if do_cap:
                steps.append("**Close CapCut** before running — the final step writes the project file (CapCut overwrites drafts if left open).")
            st.info("Before launching:\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))

        st.markdown("<br>", unsafe_allow_html=True)
        c1, c2 = st.columns([4, 1])
        with c1:
            start = st.button(
                "🚀 Launch Production Agent",
                type="primary", 
                use_container_width=True,
                help="Spawns the background automation agent. A console window will launch to run the process."
            )
        with c2:
            if st.button("🔄 Refresh Page State", use_container_width=True, help="Reload file counts and logs to see progress updates."):
                st.toast("Refreshed", icon="🔄")
                st.rerun()

        if start:
            mode_map = {FULL:"both","Voice only":"voice","Images only":"images","CapCut only":"capcut"}
            cmd = [
                sys.executable, str(config.PROJECT_ROOT / "agent.py"),
                "--input", st.session_state.input_file_path,
                "--mode", mode_map[run_mode],
                "--submit-delay", str(st.session_state.submit_delay),
                "--download-res", st.session_state.download_res,
            ]
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(cmd, creationflags=flags, cwd=str(config.PROJECT_ROOT))
            st.success("Background Agent successfully started. Use the **Refresh** button to update stats.")
            st.toast("Agent launched!", icon="🚀")

        # Live terminal log
        log_path = root / config.LOG_FILE
        if log_path.exists():
            st.markdown("<br>### 📟 Agent Terminal Activity", unsafe_allow_html=True)
            try:
                raw = log_path.read_text(encoding="utf-8").splitlines()[-60:]
                html_lines = []
                for l in raw:
                    if "[ERROR]" in l: html_lines.append(f"<span class='err'>{l}</span>")
                    elif "[WARN]"  in l: html_lines.append(f"<span class='warn'>{l}</span>")
                    elif "[OK]"    in l: html_lines.append(f"<span class='ok'>{l}</span>")
                    else: html_lines.append(l)
                
                # Render terminal block with Javascript auto-scroll
                st.markdown(
                    f"<div class='log-box' id='terminal-log'>{'<br>'.join(html_lines)}</div>"
                    f"""<script>
                        var log = document.getElementById('terminal-log');
                        if (log) {{ log.scrollTop = log.scrollHeight; }}
                    </script>""",
                    unsafe_allow_html=True
                )
            except Exception:
                pass


# ── Tab 3: Results Gallery ──
with tab_results:
    if not st.session_state.parsed:
        empty_state("📊", "No parsed episode to view", "Load an episode input package in the first tab to view generated audio and image galleries.")
    else:
        root, ep = ep_root()
        voice_dir = root / "voice"
        image_dir = root / "images"

        wavs = sorted(voice_dir.glob("*.wav")) if voice_dir.exists() else []
        imgs = sorted(image_dir.glob("*.png")) if image_dir.exists() else []

        st.markdown("<br>", unsafe_allow_html=True)
        cols = st.columns(3)
        cols[0].markdown(f"<div class='kpi-card blue'><div class='kpi-num'>ep{ep}</div><div class='kpi-label'>Episode</div></div>", unsafe_allow_html=True)
        cols[1].markdown(f"<div class='kpi-card purple'><div class='kpi-num'>{len(wavs)}</div><div class='kpi-label'>Audio Assets</div></div>", unsafe_allow_html=True)
        cols[2].markdown(f"<div class='kpi-card green'><div class='kpi-num'>{len(imgs)}</div><div class='kpi-label'>Image Assets</div></div>", unsafe_allow_html=True)

        report = root / config.REPORT_FILE
        if report.exists():
            st.markdown("<br>", unsafe_allow_html=True)
            with st.expander("📄 Agent Production Report", expanded=True):
                st.code(report.read_text(encoding="utf-8"), language="text")

        st.markdown("<br>### 🎙️ Narrator Voiceover Tracks", unsafe_allow_html=True)
        if wavs:
            for f in wavs:
                with st.container():
                    ca, cb = st.columns([4, 1])
                    with ca:
                        st.markdown(f"🔊 **Track:** `{f.name}`")
                    with cb:
                        st.caption(f"💾 Size: {f.stat().st_size/1024:.1f} KB")
                    st.audio(str(f))
                    st.markdown("<hr style='border-color: rgba(255,255,255,0.03); margin: 0.6rem 0;'>", unsafe_allow_html=True)
        else:
            empty_state("🔊", "No voiceover tracks generated yet", "Run the voice pipeline tab or trigger the production agent to generate WAV narration.")

        st.markdown("<br>### 🖼️ Google Flow Image Assets", unsafe_allow_html=True)
        if imgs:
            # Interactive hover-zoom layout grid
            cols = st.columns(4)
            for i, f in enumerate(imgs):
                with cols[i % 4]:
                    st.image(str(f), use_container_width=True, caption=f.name)
        else:
            empty_state("🖼️", "No generated images found", "Generate images via browser automation to populate the visual library.")

        log_path = root / config.LOG_FILE
        if log_path.exists():
            st.markdown("<br>", unsafe_allow_html=True)
            with st.expander("🪵 Full Pipeline Activity Log", expanded=False):
                st.code(log_path.read_text(encoding="utf-8"), language="text")
