import os, sys, subprocess, json, re, time
from pathlib import Path
import streamlit as st

sys.path.insert(0, str(Path(__file__).parent))
import config
from core import identity
from core.parser import parse_input_file
from core.progress import ProgressTracker
from ui.phase_tracker import render_phase_tracker
from ui.approval_panel import render_approval_panel
from styles import CSS

def get_current_phase(log_path: Path) -> str:
    if not log_path.exists():
        return "parse"
    try:
        content = log_path.read_text(encoding="utf-8")
        # Find the last occurrence of "[NODE] Entered " or finish message
        lines = content.splitlines()
        for line in reversed(lines):
            if "[NODE] Entered " in line:
                node = line.split("[NODE] Entered ")[1].strip()
                if "parse" in node: return "parse"
                if "voice" in node: return "voice"
                if "image" in node: return "images"
                if "transcribe" in node: return "transcribe"
                if "align" in node: return "align"
                if "plan" in node: return "plan"
                if "build" in node: return "build"
                if "report" in node: return "done"
        if "Agent process completed" in content:
            return "done"
    except Exception:
        pass
    return "parse"


# Node name -> (emoji, human headline) shown as the live status banner.
# Ordered roughly by pipeline sequence; matched by substring against the most
# recent "[NODE] Entered <name>" line, so retry/wait/verify variants of a
# node (e.g. voice_retry_node, image_verify_node) fall under the same headline.
_STATUS_HEADLINES = [
    ("parse_node",         ("📄", "Parsing input file...")),
    ("route_node",         ("🧭", "Routing pipeline phases...")),
    ("voice_retry_node",   ("🔁", "Retrying failed voiceovers...")),
    ("voice_node",         ("🎙️", "Generating voiceovers...")),
    ("image_retry_node",   ("🔁", "Retrying failed images...")),
    ("image_verify_node",  ("🔎", "Verifying generated images...")),
    ("image_node",         ("🖼️", "Generating images...")),
    ("transcribe_node",    ("🎤", "Transcribing narration for precise timing...")),
    ("align_node",         ("📐", "Aligning images to narration timing...")),
    ("capcut_plan_retry_node", ("🤖", "Senior Editor is revising the edit plan...")),
    ("capcut_plan_node",   ("🤖", "Senior Editor is planning the edit...")),
    ("capcut_build_node",  ("🔨", "Building the CapCut project...")),
    ("report_node",        ("📊", "Writing final report...")),
]

# Fine-grained "── Voice 3/10: ch 03 ──" / "── Image 12/144: prompt 042 ──"
# progress lines emitted by voice_node/image_node — surfaced as the detail
# line under the headline so the status banner reads like a real progress
# indicator, not just a static phase name.
_PROGRESS_LINE_RE = re.compile(r"── (Voice|Image) (\d+)/(\d+):\s*(.+?)\s*──")


def agent_already_running(episode_root: Path) -> int | None:
    """PID of a live agent for this episode (via its agent.lock), else None.
    Prevents launching a second concurrent agent — proven (ep5 logs) to fork
    the checkpoint thread and trap the pipeline in an endless approval loop."""
    lock = episode_root / "agent.lock"
    if not lock.exists():
        return None
    try:
        pid = int(lock.read_text(encoding="utf-8").strip())
    except Exception:
        return None
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=10,
        ).stdout
        return pid if str(pid) in out else None
    except Exception:
        return None


def get_status_summary(log_path: Path, plan_file: Path, approved_file: Path) -> dict:
    """Richer live status than get_current_phase(): a headline + detail line
    derived from the most recent meaningful log lines, plus explicit
    paused/done/error flags the UI renders distinct banners for."""
    result = {"emoji": "⏳", "headline": "Not started yet", "detail": "", "state": "idle"}

    if not log_path.exists():
        # No log yet, but a plan file is already sitting on disk (earliest
        # possible paused state, before this process has written anything).
        if plan_file.exists() and not approved_file.exists():
            result.update(emoji="⏸️", headline="Paused — awaiting your approval",
                           detail="Review the EditPlan checklist below, then approve to continue.", state="paused")
        return result

    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except Exception:
        return result

    # Scan from the most recent line backwards and act on whichever relevant
    # marker (done / error / node-entry) is encountered FIRST — i.e. whichever
    # actually happened most recently. agent_log.txt accumulates across
    # multiple separate runs of the same episode (never truncated), so a
    # naive "does 'completed successfully' appear ANYWHERE in the file" check
    # would keep reporting an old run's success even after a brand new run
    # started fresh and hit an error.
    headline_emoji, headline_text, current_node = "⏳", "Starting up...", None
    for idx in range(len(lines) - 1, -1, -1):
        line = lines[idx]
        if "Agent process completed successfully" in line:
            result.update(emoji="✅", headline="All done!", detail="Pipeline finished — check the Results tab.", state="done")
            return result
        if "Graph execution interrupted by error" in line:
            last_err = next((l for l in reversed(lines[:idx + 1]) if "[ERROR]" in l), line)
            result.update(emoji="🛑", headline="Stopped on an error", detail=last_err, state="error")
            return result
        if "[NODE] Entered " in line:
            node = line.split("[NODE] Entered ")[1].strip()
            if node.startswith("__"):
                continue  # "__interrupt__" etc. — engine event, keep scanning for a real node
            current_node = node
            for key, (emoji, text) in _STATUS_HEADLINES:
                if key in node:
                    headline_emoji, headline_text = emoji, text
                    break
            break

    # A plan file existing doesn't by itself mean "genuinely paused" — if the
    # backend detected the checkpoint was stale (e.g. transcript.json was
    # deleted by hand) it does a full restart, which re-enters earlier nodes
    # while the STALE edit_plan.json is still sitting on disk until
    # capcut_plan_node overwrites it. Only report "Paused" when the backend's
    # own most-recently-entered node is actually the planning step or later
    # (or we have no log evidence either way yet) — otherwise show what it's
    # really doing (the headline/detail computed below).
    plan_stage_or_later = current_node is not None and any(
        key in current_node for key in
        ("capcut_plan_node", "capcut_plan_retry_node", "capcut_build_node", "report_node"))
    if plan_file.exists() and not approved_file.exists() and (current_node is None or plan_stage_or_later):
        result.update(emoji="⏸️", headline="Paused — awaiting your approval",
                       detail="Review the EditPlan checklist below, then approve to continue.", state="paused")
        return result

    detail = ""
    for line in reversed(lines):
        m = _PROGRESS_LINE_RE.search(line)
        if m:
            kind, i, total, what = m.groups()
            detail = f"{kind} {i}/{total} — {what}"
            break
        if "[WARN]" in line or "[ERROR]" in line:
            detail = line.split("] ", 2)[-1] if line.count("] ") >= 2 else line
            break

    result.update(emoji=headline_emoji, headline=headline_text, detail=detail, state="running")
    return result

# ── Page Configuration ──
st.set_page_config(
    page_title="CineFlow Studio",
    page_icon="🎬",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Inject FontAwesome 6 (link tag is required — @import is CSP-blocked in Streamlit)
st.markdown(
    '<link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css">',
    unsafe_allow_html=True
)

# Inject Master CSS Stylesheet
st.markdown(CSS, unsafe_allow_html=True)


def sync_input_package(filepath: str | None = None) -> bool:
    """Parse and sync an input package file into session state."""
    target = filepath or st.session_state.get("input_file_path")
    if not target or not Path(target).exists():
        tmp = config.PROJECT_ROOT / "templates" / "_uploaded_input.txt"
        if tmp.exists():
            target = str(tmp)
    if target and Path(target).exists():
        try:
            ch, im, meta = parse_input_file(target)
            st.session_state.update(
                chapters=ch,
                images=im,
                metadata=meta,
                input_file_path=target,
                parsed=True,
            )
            return True
        except Exception:
            return False
    return False


def get_discovered_episodes():
    """Scan config.OUTPUT_DIR for existing episodes and their runtime status."""
    episodes = []
    if not config.OUTPUT_DIR.exists():
        return episodes
    for ch_dir in config.OUTPUT_DIR.iterdir():
        if not ch_dir.is_dir():
            continue
        for ep_dir in ch_dir.iterdir():
            if not ep_dir.is_dir() or not ep_dir.name.startswith("ep"):
                continue
            pid = agent_already_running(ep_dir)
            has_plan = (ep_dir / "edit_plan.json").exists()
            has_approved = (ep_dir / "edit_plan_approved.json").exists()
            log_p = ep_dir / "agent_log.txt"
            status = get_status_summary(log_p, ep_dir / "edit_plan.json", ep_dir / "edit_plan_approved.json") if log_p.exists() else {}
            episodes.append({
                "channel_dir": ch_dir.name,
                "folder_name": ep_dir.name,
                "episode": ep_dir.name[2:].replace("_short", ""),
                "format": "shorts" if "_short" in ep_dir.name else "video",
                "path": ep_dir,
                "pid": pid,
                "has_plan": has_plan,
                "has_approved": has_approved,
                "status_state": status.get("state", "idle"),
                "status_emoji": status.get("emoji", "📁"),
                "headline": status.get("headline", ""),
                "mtime": ep_dir.stat().st_mtime,
            })
    episodes.sort(key=lambda x: (x["pid"] is not None, x["mtime"]), reverse=True)
    return episodes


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

    # 1. If session has no parsed data, attempt to auto-restore from uploaded file
    if not st.session_state.parsed or not st.session_state.images:
        sync_input_package()
    # 2. If already parsed, but file on disk has more beats (e.g. parser was updated)
    elif st.session_state.input_file_path and Path(st.session_state.input_file_path).exists():
        try:
            ch, im, meta = parse_input_file(st.session_state.input_file_path)
            if len(im) > len(st.session_state.images):
                st.session_state.update(chapters=ch, images=im, metadata=meta)
        except Exception:
            pass

init()

def ep_root():
    # Mirror parse_node / agent.py exactly (shared identity helpers) so the UI
    # reads the right folder for progress, logs, results, etc.
    meta = st.session_state.metadata
    return identity.episode_root(meta), meta.get("episode", "x")


def empty_state(icon, title, subtitle):
    if icon.startswith("fa-"):
        icon_html = f"<div class='empty-state-icon'><i class='{icon}'></i></div>"
    else:
        icon_html = f"<div class='empty-state-emoji'>{icon}</div>"
    st.markdown(f"""
    <div class='empty-state-card'>
        {icon_html}
        <div class='empty-state-title'>{title}</div>
        <div class='empty-state-subtitle'>{subtitle}</div>
    </div>
    """, unsafe_allow_html=True)

def custom_progress(current, total, label):
    val = current / total if total else 0.0
    val_clamped = min(1.0, max(0.0, val))
    pct = int(val_clamped * 100)
    st.markdown(f"""
    <div style='display: flex; justify-content: space-between; align-items: center; margin-bottom: 6px; margin-top: 10px;'>
        <span style='font-size: 0.88rem; font-weight: 600; color: #cbd5e1;'>{label}</span>
        <span style='font-size: 0.88rem; font-weight: 700; color: #34d399;'>{current}/{total} ({pct}%)</span>
    </div>
    """, unsafe_allow_html=True)
    st.progress(val_clamped)


# ── Sidebar Brand & Options ──
with st.sidebar:
    st.markdown("""
    <div class='sidebar-brand'>
        <div class='sidebar-brand-icon'><i class="fa-solid fa-film"></i></div>
        <div class='sidebar-brand-name'>CINEFLOW</div>
        <div class='sidebar-brand-sub'>Production Studio</div>
    </div>
    """, unsafe_allow_html=True)

    key_ok = bool(config.GEMINI_API_KEYS)
    st.markdown(f"""
    <div class="sidebar-stat-row">
        <span class="sidebar-stat-label"><i class="fa-solid fa-key sidebar-icon"></i> API Keys</span>
        <span class="badge {'ok' if key_ok else 'off'}">{'Connected' if key_ok else 'Missing'}</span>
    </div>
    <div class="sidebar-stat-row" style="margin-bottom: 1rem;">
        <span class="sidebar-stat-label"><i class="fa-solid fa-waveform-lines sidebar-icon"></i> TTS Voice</span>
        <span class="sidebar-stat-value">{config.VOICE_NAME}</span>
    </div>
    """, unsafe_allow_html=True)

    st.markdown("<hr style='border-color:rgba(255,255,255,0.05); margin: 0.5rem 0;'>", unsafe_allow_html=True)
    st.markdown("<span class='sidebar-section-title'><i class='fa-solid fa-sliders'></i> Generation</span>", unsafe_allow_html=True)

    st.session_state.download_res = st.selectbox(
        "Download Resolution",
        ["1K", "1K"],
        index=["1K","1K"].index(st.session_state.download_res),
        help="Select standard (1K) or high resolution (1K) downloads."
    )

    st.session_state.submit_delay = st.slider(
        "Submit delay (seconds)",
        2, 15,
        int(st.session_state.submit_delay),
        help="Wait time between firing prompts to avoid server rate limits."
    )

    discovered_eps = get_discovered_episodes()
    if discovered_eps:
        st.markdown("<hr style='border-color:rgba(255,255,255,0.05); margin: 1rem 0 0.5rem 0;'>", unsafe_allow_html=True)
        st.markdown("<span class='sidebar-section-title'><i class='fa-solid fa-folder-tree'></i> Episode Workspace</span>", unsafe_allow_html=True)

        current_ep = (st.session_state.metadata or {}).get("episode", "")
        ep_options = []
        default_idx = 0
        for idx, ep_info in enumerate(discovered_eps):
            tag = ""
            if ep_info["pid"]:
                tag = f" 🟢 Live (PID {ep_info['pid']})"
            elif ep_info["has_plan"] and not ep_info["has_approved"]:
                tag = " ⏸️ Needs Approval"
            elif ep_info["status_state"] == "done":
                tag = " ✅ Done"
            label = f"{ep_info['channel_dir']}/{ep_info['folder_name']}{tag}"
            ep_options.append((label, ep_info))
            if ep_info["episode"] == current_ep:
                default_idx = idx

        sel_label, sel_info = st.selectbox(
            "Active Episode Folder",
            ep_options,
            index=default_idx,
            format_func=lambda x: x[0],
            help="Select an existing episode to inspect progress, approve EditPlan, or view media gallery."
        )

        col_s1, col_s2 = st.columns([1, 1])
        with col_s1:
            if st.button("🔄 Sync Disk", use_container_width=True, help="Re-sync current episode with files on disk"):
                sync_input_package()
                st.toast("Synced with disk!", icon="🔄")
                st.rerun()

        # Handle user switching to another episode
        if sel_info["episode"] != current_ep:
            tmp_f = config.PROJECT_ROOT / "templates" / "_uploaded_input.txt"
            matched = False
            if tmp_f.exists():
                try:
                    ch, im, meta = parse_input_file(str(tmp_f))
                    if meta.get("episode") == sel_info["episode"]:
                        st.session_state.update(
                            chapters=ch,
                            images=im,
                            metadata=meta,
                            input_file_path=str(tmp_f),
                            parsed=True,
                        )
                        matched = True
                except Exception:
                    pass
            if not matched:
                st.session_state.metadata = {
                    "episode": sel_info["episode"],
                    "channel_dir": sel_info["channel_dir"],
                    "format": sel_info["format"],
                }
                st.session_state.parsed = True
            st.rerun()

    if st.session_state.parsed:
        st.markdown("<hr style='border-color:rgba(255,255,255,0.05); margin: 1rem 0 0.5rem 0;'>", unsafe_allow_html=True)
        st.markdown("<span class='sidebar-section-title'><i class='fa-solid fa-chart-bar'></i> Package Metrics</span>", unsafe_allow_html=True)
        meta = st.session_state.metadata
        st.markdown(f"""
        <div class="sidebar-stat-row">
            <span class="sidebar-stat-label"><i class="fa-solid fa-clapperboard sidebar-icon"></i> Episode</span>
            <span class="sidebar-stat-value">ep{meta.get('episode','?')}</span>
        </div>
        <div class="sidebar-stat-row">
            <span class="sidebar-stat-label"><i class="fa-solid fa-scroll sidebar-icon"></i> Chapters</span>
            <span class="sidebar-stat-value">{len(st.session_state.chapters)}</span>
        </div>
        <div class="sidebar-stat-row">
            <span class="sidebar-stat-label"><i class="fa-solid fa-image sidebar-icon"></i> Prompts</span>
            <span class="sidebar-stat-value">{len(st.session_state.images)}</span>
        </div>
        """, unsafe_allow_html=True)


# ── Animated Hero Section ──
st.markdown("""
<div class='hero-container'>
  <div class='hero-pattern'></div>
  <div class='hero-badge'><i class="fa-solid fa-bolt"></i>&nbsp;V2.0 PRODUCTION ENGINE</div>
  <h1 class='hero-title'>
    <span class='hero-title-icon'><i class="fa-solid fa-film"></i></span>
    <span class='hero-title-text'>CineFlow Studio</span>
  </h1>
  <p class='hero-subtitle'>Automated Video Production Pipeline &mdash; Generates rich narration voiceovers and high-fidelity visual scenes in parallel.</p>
</div>
""", unsafe_allow_html=True)

# ── Alert: Active Episode Awaiting Approval ──
if st.session_state.parsed:
    _root, _ep = ep_root()
    _log_p = _root / "agent_log.txt"
    _plan_p = _root / "edit_plan.json"
    _appr_p = _root / "edit_plan_approved.json"
    _top_status = get_status_summary(_log_p, _plan_p, _appr_p) if _log_p.exists() or _plan_p.exists() else {}
    if _top_status.get("state") == "paused":
        st.markdown(
            f"""<div class='alert-card paused' style='margin-bottom: 1.2rem; display: flex; align-items: center; gap: 12px;'>
                <i class='fa-solid fa-circle-pause' style='font-size: 1.5rem; color: #fbbf24;'></i>
                <div style='flex: 1;'>
                    <b style='color: #fbbf24; font-size: 1rem;'>Episode ep{_ep} is Paused &mdash; Senior Editor EditPlan is Awaiting Approval!</b>
                    <div style='color: #cbd5e1; font-size: 0.86rem; margin-top: 2px;'>
                        The background agent is currently waiting for your review. Switch to the <b>Run Pipeline</b> tab below to review and approve the checklist.
                    </div>
                </div>
            </div>""",
            unsafe_allow_html=True,
        )

tab_upload, tab_run, tab_results = st.tabs([
    "\u2009\u2009Upload & Parse",
    "\u2009\u2009Run Pipeline",
    "\u2009\u2009Results Gallery",
])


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

    st.markdown("<br>", unsafe_allow_html=True)
    _, col_btn, _ = st.columns([1.5, 1.2, 1.5])
    with col_btn:
        parse_triggered = st.button("Parse Input Package", type="primary", use_container_width=True, help="Extract script chapters, video titles, and image generation prompts from your file.")

    if parse_triggered:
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
        _beats      = st.session_state.images
        _vid_count  = sum(1 for b in _beats if b.get("media_type") == "video")
        _img_count  = sum(1 for b in _beats if b.get("media_type") == "image")
        _has_master = bool(meta.get("master_style"))
        cols = st.columns(5)
        cards = [
            ("blue",   len(st.session_state.chapters),  "Chapters",        "fa-solid fa-scroll"),
            ("green",  _vid_count,                       "Video Clips",     "fa-solid fa-video"),
            ("amber",  _img_count,                       "Image Stills",    "fa-solid fa-image"),
            ("purple", config.VOICE_NAME,                "Voice Engine",    "fa-solid fa-waveform-lines"),
            ("green" if _has_master else "amber",
             "YES" if _has_master else "NO",             "Master Style",    "fa-solid fa-palette"),
        ]
        for col, (cls, val, label, icon) in zip(cols, cards):
            col.markdown(
                f"<div class='kpi-card {cls}'>"
                f"<div class='kpi-icon'><i class='{icon}'></i></div>"
                f"<div class='kpi-num'>{val}</div>"
                f"<div class='kpi-label'>{label}</div></div>",
                unsafe_allow_html=True
            )

        if meta.get("video_title"):
            st.markdown("<br>", unsafe_allow_html=True)
            st.markdown(
                f"<div class='alert-card'>"
                f"<i class='fa-solid fa-clapperboard'></i>"
                f"<span><b>Active Video Title:</b> {meta['video_title']}</span>"
                f"</div>",
                unsafe_allow_html=True
            )

        st.markdown("<br>", unsafe_allow_html=True)
        col1, col2 = st.columns(2)
        with col1:
            st.markdown(f"<h3 style='color:#f1f5f9; font-weight:700; margin-bottom:0.8rem;'><i class='fa-solid fa-scroll' style='color:#10b981; margin-right:8px;'></i>Script Chapters ({len(st.session_state.chapters)})</h3>", unsafe_allow_html=True)
            for c in st.session_state.chapters:
                st.markdown(f"""
                <div class="preview-card">
                    <div class="preview-card-header">
                        <span class="preview-card-title">Ch {c['number']} &mdash; {c['name']}</span>
                        <span class="preview-card-meta"><i class="fa-solid fa-file-lines" style="margin-right:3px;"></i>Script</span>
                    </div>
                    <div class="preview-card-text">{c['text'][:220]}&hellip;</div>
                </div>
                """, unsafe_allow_html=True)
        with col2:
            st.markdown(f"<h3 style='color:#f1f5f9; font-weight:700; margin-bottom:0.8rem;'><i class='fa-solid fa-image' style='color:#3b82f6; margin-right:8px;'></i>Visual Beats ({len(st.session_state.images)})</h3>", unsafe_allow_html=True)

            # Count helpers
            _vid_beats  = sum(1 for b in st.session_state.images if b.get("media_type") == "video")
            _img_beats  = sum(1 for b in st.session_state.images if b.get("media_type") == "image")
            st.caption(f"🎬 {_vid_beats} video clips &nbsp;&nbsp;|&nbsp;&nbsp; 🖼️ {_img_beats} image stills")

            for im in st.session_state.images:
                is_vid      = im.get("media_type") == "video"
                beat_type   = im.get("beat_type", "IMAGE")
                beat_full   = im.get("beat_type_full", beat_type)
                label       = im.get("clip_label") or im.get("number", "?")
                script_line = im.get("script", "")
                components  = im.get("prompt_components", {})
                has_struct  = im.get("has_structured_prompt", False)

                # Beat type badge colour
                if is_vid:
                    badge_bg, badge_fg = "#1d4ed8", "#93c5fd"
                    badge_icon = "fa-video"
                    kind = "Video Clip"
                else:
                    badge_bg, badge_fg = "#065f46", "#6ee7b7"
                    badge_icon = "fa-image"
                    kind = "Image"

                # Compact header with type badge
                st.markdown(
                    f"""<div class="preview-card prompt-card" style="margin-bottom:6px;">
                        <div class="preview-card-header" style="flex-wrap:wrap; gap:4px;">
                            <span class="preview-card-title">
                                <i class="fa-solid {badge_icon}" style="color:{badge_fg}; margin-right:5px;"></i>
                                Beat {label} &nbsp;
                                <span style="background:{badge_bg}; color:{badge_fg}; font-size:0.68rem;
                                             padding:2px 7px; border-radius:10px; font-weight:700;
                                             white-space:nowrap;">{beat_type}</span>
                            </span>
                            <span class="preview-card-meta">
                                <i class="fa-solid fa-clock" style="margin-right:3px;"></i>{im.get('timestamp', '?')}
                                &nbsp;·&nbsp;{im.get('clip_seconds', '?')}s
                            </span>
                        </div>
                        {f'<div class="preview-card-text" style="font-style:italic; color:#94a3b8; font-size:0.8rem; padding:4px 0 2px 0;">&ldquo;{script_line[:120]}&hellip;&rdquo;</div>' if script_line else ''}
                        <div class="preview-card-text">{im.get('prompt', '')[:180]}&hellip;</div>
                    </div>""",
                    unsafe_allow_html=True
                )

                # If the beat has structured prompt keys, show them as an expander
                if has_struct and components:
                    with st.expander(f"🔍 Prompt layers — Beat {label}", expanded=False):
                        _key_icons = {
                            "SUBJECTS": "👤", "SUBJECT": "👤", "CHARACTERS": "👤", "CHARACTER": "👤",
                            "CAMERA": "📷", "SHOT": "📷", "FRAMING": "📷",
                            "APERTURE": "🔆", "DEPTH": "🔆",
                            "LIGHTING": "💡", "LIGHT": "💡",
                            "COMPOSITION": "📐",
                            "FOREGROUND": "🌿", "MIDGROUND": "🏞️", "BACKGROUND": "🌄",
                            "ATMOSPHERE": "🌫️", "MOOD": "🎭", "TONE": "🎨",
                            "ATTIRE": "👘", "WARDROBE": "👘", "COSTUME": "👘",
                            "SAFETY": "🛡️",
                        }
                        _col_a, _col_b = st.columns(2)
                        items = list(components.items())
                        for idx, (k, v) in enumerate(items):
                            icon = _key_icons.get(k.upper(), "📌")
                            target_col = _col_a if idx % 2 == 0 else _col_b
                            target_col.markdown(
                                f"**{icon} {k.title()}**  \n{v[:120]}{'…' if len(v) > 120 else ''}",
                            )
    else:
        empty_state("fa-solid fa-folder-open", "No input package loaded", "Upload a master input text file or specify a file path above to parse chapters and image prompts.")


# ── Tab 2: Run Pipeline ──
with tab_run:
    if not st.session_state.parsed:
        empty_state("fa-solid fa-circle-play", "Pipeline ready to launch", "You need to upload and parse an input file in the first tab before launching the pipeline.")
    else:
        root, ep = ep_root()
        channel_dir = st.session_state.metadata.get("channel_dir", "")
        ep_folder = identity.episode_folder(st.session_state.metadata)
        draft_name = identity.draft_name(st.session_state.metadata)
        progress = ProgressTracker(str(root / config.PROGRESS_FILE))
        n_ch = len(st.session_state.chapters)
        n_im = len(st.session_state.images)

        # ── Handle Re-plan Action ──
        if st.session_state.get("trigger_replan"):
            st.session_state.trigger_replan = False
            for fn in ("edit_plan.json", "edit_plan_approved.json"):
                fp = root / fn
                if fp.exists():
                    try:
                        fp.unlink()
                    except Exception:
                        pass
            st.success("Re-plan triggered: EditPlan cleared. You can now re-run the agent.")
            st.rerun()

        # ── Render Phase Tracker Stepper ──
        log_path = root / "agent_log.txt"
        current_phase = get_current_phase(log_path) if log_path.exists() else "parse"
        st.markdown("<br>", unsafe_allow_html=True)
        render_phase_tracker(current_phase)

        # ── Live status banner — the agent runs as a SEPARATE background
        #    process (see the "Launch Production Agent" button below), so this
        #    page never updates on its own. Without auto-refresh, approving the
        #    EditPlan looks like it "does nothing": the click causes exactly
        #    one rerun, then the page sits frozen on that snapshot while the
        #    agent keeps working (transcribe/align/build/report) invisibly in
        #    its own console window. Auto-refresh (below) is what actually
        #    surfaces that ongoing progress.
        status = get_status_summary(log_path, root / "edit_plan.json", root / "edit_plan_approved.json")
        banner_class = {"paused": "paused", "error": "error", "done": "success"}.get(status["state"], "")
        detail_html = f"<div class='status-detail'>{status['detail']}</div>" if status["detail"] else ""
        st.markdown(
            f"<div class='alert-card {banner_class}'><i class='fa-solid fa-circle-info'></i>"
            f"<div class='status-banner'><div class='status-headline'>{status['emoji']} {status['headline']}</div>{detail_html}</div></div>",
            unsafe_allow_html=True,
        )

        col_auto, col_interval, _ = st.columns([1.3, 1, 2])
        with col_auto:
            # Off by default and NOT auto-enabled — this reloads the whole
            # browser tab (the only no-extra-dependency way to auto-update a
            # Streamlit page), which is disruptive if it fires too often, so
            # it's opt-in and the interval is generous by default.
            auto_refresh = st.checkbox("🔄 Auto-refresh page", value=False,
                                        help="Reloads this browser tab periodically so you can watch progress without "
                                             "clicking Refresh manually. Off by default since it's a full page reload, "
                                             "not a gentle update — turn it on only while you're actively watching.")
        with col_interval:
            interval = st.selectbox("Every", [15, 30, 60], index=0, format_func=lambda s: f"{s}s",
                                     disabled=not auto_refresh, label_visibility="collapsed")
        if auto_refresh and status["state"] in ("running", "paused"):
            st.markdown(f'<meta http-equiv="refresh" content="{interval}">', unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)
        FULL = "🎬 Full video (voice → images → CapCut)"
        run_mode = st.radio(
            "What to produce",
            [FULL, "Voice only", "Images only", "CapCut only"],
            horizontal=True,
            help="Full video runs all three phases automatically: TTS narration, "
                 "visual scene images, then assembles the CapCut project. The other "
                 "options run just one phase.",
        )
        st.session_state.run_mode = run_mode
        do_voice = run_mode in (FULL, "Voice only")
        do_img   = run_mode in (FULL, "Images only")
        do_cap   = run_mode in (FULL, "CapCut only")

        LONGFORM = "🎬 Long-form (16:9)"
        SHORTS   = "📱 Short (9:16 · ≤70s)"
        # Default from the input file's optional "FORMAT: shorts" line, so a
        # shorts input auto-selects the right format; the radio still wins.
        meta_fmt = (st.session_state.metadata or {}).get("format", "video")
        fmt_choice = st.radio(
            "Format",
            [LONGFORM, SHORTS],
            index=1 if meta_fmt == "shorts" else 0,
            horizontal=True,
            help="Shorts builds the CapCut project on a vertical 1080×1920 canvas. "
                 "Everything else in the pipeline is identical.",
        )
        st.session_state.video_format = "shorts" if fmt_choice == SHORTS else "video"
        # The radio overrides the file's FORMAT: line and is passed to the agent
        # as --format, which changes the output folder/draft/thread identity.
        # Mirror it into metadata and rerun so ep_root/draft_name (computed
        # above) immediately point at the folder the agent will actually use.
        if st.session_state.metadata.get("format", "video") != st.session_state.video_format:
            st.session_state.metadata["format"] = st.session_state.video_format
            st.rerun()
        if st.session_state.video_format == "shorts":
            st.markdown(
                "<div class='alert-card'><i class='fa-solid fa-mobile-screen'></i> "
                "<span><b>Shorts mode:</b> vertical 1080×1920 canvas. Keep total narration ≤ ~70s, "
                "and write image prompts that request <b>vertical (9:16)</b> images.</span></div>",
                unsafe_allow_html=True,
            )

        st.markdown("<br>", unsafe_allow_html=True)

        if do_voice:
            st.markdown(
                f"<div class='phase-card voice'>"
                f"<div class='phase-title'><i class='fa-solid fa-microphone-lines'></i> Phase 1 &mdash; Narrative Voiceovers</div>"
                f"<div class='phase-desc'>Processes {n_ch} chapters with Gemini TTS &rarr; saved to <code>output/{channel_dir}/{ep_folder}/voice/</code></div>"
                f"</div>", unsafe_allow_html=True
            )
        if do_img:
            img_engine_name = "Google Flow" if config.IMAGE_MODE == "flow" else "Gemini Image API"
            st.markdown(
                f"<div class='phase-card'>"
                f"<div class='phase-title'><i class='fa-solid fa-paintbrush'></i> Phase 2 &mdash; Automated Illustration Images</div>"
                f"<div class='phase-desc'>Submits {n_im} prompts to {img_engine_name} at {st.session_state.download_res} quality &rarr; saved to <code>output/{channel_dir}/{ep_folder}/images/</code></div>"
                f"</div>", unsafe_allow_html=True
            )
        if do_cap:
            st.markdown(
                f"<div class='phase-card capcut'>"
                f"<div class='phase-title'><i class='fa-solid fa-film'></i> Phase 3 &mdash; CapCut Video Assembly</div>"
                f"<div class='phase-desc'>Transcribes voice, aligns images, adds captions, writes CapCut project <code>{draft_name}</code>.</div>"
                f"</div>", unsafe_allow_html=True
            )

        # ── EditPlan Checklist (HITL Approval Panel) ──
        plan_file = root / "edit_plan.json"
        approved_file = root / "edit_plan_approved.json"
        # Reuse `status` (computed above) rather than re-deriving file
        # existence here — a plan file can be stale and about to be
        # overwritten by a silent backend restart (see get_status_summary),
        # and the checklist must not invite approving a plan that's already
        # been discarded.
        if status["state"] == "paused":
            st.markdown("<br>", unsafe_allow_html=True)
            st.subheader("📋 Senior CapCut Editor - EditPlan Checklist")
            try:
                with plan_file.open(encoding="utf-8") as f:
                    edit_plan = json.load(f)
                approved_plan = render_approval_panel(edit_plan)
                if approved_plan is not None:
                    # Save approved plan atomically: agent.py polls for this
                    # exact file to EXIST as its "approved" signal, running as
                    # a separate process. Writing directly to approved_file
                    # would let it observe the file mid-write (created/
                    # truncated by open("w"), not yet fully dumped) and fail
                    # to parse an empty/partial JSON payload. Write to a temp
                    # file first, then atomically rename into place — the
                    # poller can only ever see it fully absent or fully written.
                    tmp_file = approved_file.with_suffix(".json.tmp")
                    with tmp_file.open("w", encoding="utf-8") as f:
                        json.dump(approved_plan, f, indent=2, ensure_ascii=False)
                    os.replace(tmp_file, approved_file)

                    # VERIFY it was actually picked up, don't just assume it.
                    # agent.py runs as a completely separate background process
                    # (launched via "Launch Production Agent") that polls for
                    # this exact file and deletes it once read. If that process
                    # crashed, was closed, or was never started, writing the
                    # file does nothing and the plan would look "approved" here
                    # forever while nothing actually builds — silently. Wait
                    # briefly and check whether it disappeared (consumed).
                    with st.spinner("Waiting for the background agent to pick up your approval..."):
                        picked_up = False
                        for _ in range(10):  # ~10s at 1s/poll — agent.py polls every 1s itself
                            time.sleep(1)
                            if not approved_file.exists():
                                picked_up = True
                                break

                    if picked_up:
                        st.success("Approved and picked up by the agent — it's now building the CapCut project.")
                        st.toast("Approved!", icon="✅")
                    else:
                        st.error(
                            "Approval was saved, but the background agent never picked it up within 10s. "
                            "It's likely not running anymore (closed console window, crashed, or never started). "
                            "Click **Launch Production Agent** below to start/restart it — your approval is still "
                            "saved on disk and it will pick it up as soon as it's running."
                        )
                    st.rerun()
            except Exception as exc:
                st.error(f"Error loading EditPlan: {exc}")

        # Progress stats
        st.markdown("<br>", unsafe_allow_html=True)
        ch_done = progress.chapters_done
        im_done = progress.images_done
        cap_dir = config.CAPCUT_DRAFT_DIR / draft_name
        cap_ready = (cap_dir / "draft_content.json").exists()
        cap_dur = "—"
        if cap_ready:
            try:
                cap_dur = f"{json.loads((cap_dir/'draft_content.json').read_text(encoding='utf-8')).get('duration',0)/1e6:.0f}s"
            except Exception:
                cap_dur = "ready"
        cols = st.columns(4)
        cols[0].markdown(f"<div class='kpi-card purple'><div class='kpi-icon'><i class='fa-solid fa-microphone-lines'></i></div><div class='kpi-num'>{ch_done}/{n_ch}</div><div class='kpi-label'>Voice Finished</div></div>", unsafe_allow_html=True)
        cols[1].markdown(f"<div class='kpi-card blue'><div class='kpi-icon'><i class='fa-solid fa-image'></i></div><div class='kpi-num'>{im_done}/{n_im}</div><div class='kpi-label'>Images Finished</div></div>", unsafe_allow_html=True)
        cols[2].markdown(f"<div class='kpi-card green'><div class='kpi-icon'><i class='fa-solid fa-film'></i></div><div class='kpi-num'>{cap_dur}</div><div class='kpi-label'>CapCut Project</div></div>", unsafe_allow_html=True)

        eta = []
        if do_img and (n_im-im_done)>0:
            eta.append(f"~{(n_im-im_done)*55//60}m imgs")
        if do_voice and (n_ch-ch_done)>0:
            eta.append(f"~{(n_ch-ch_done)*20}s voice")
        cols[3].markdown(f"<div class='kpi-card amber'><div class='kpi-icon'><i class='fa-solid fa-clock'></i></div><div class='kpi-num'>{' · '.join(eta) if eta else '✓ Done'}</div><div class='kpi-label'>ETA</div></div>", unsafe_allow_html=True)

        st.markdown("<br>", unsafe_allow_html=True)
        if n_ch and do_voice: 
            custom_progress(ch_done, n_ch, "Narrative Voiceovers Generation Progress")
        if n_im and do_img: 
            custom_progress(im_done, n_im, "Google Flow Image Automation Progress")

        if progress.chapters_done or progress.images_done or progress.data.get("submitted_prompts"):
            st.markdown("<br>", unsafe_allow_html=True)
            st.markdown(
                "<div class='alert-card'><i class='fa-solid fa-circle-info'></i> "
                "<span>Previous progress detected &mdash; completed steps will be skipped automatically on start.</span></div>",
                unsafe_allow_html=True
            )
            _, col_reset, _ = st.columns([1.5, 1.2, 1.5])
            with col_reset:
                reset_triggered = st.button("Reset Pipeline Progress", type="secondary", use_container_width=True, help="Clear the saved progress file to force regenerate all audio and image files.")
            if reset_triggered:
                progress.reset()
                for fn in ("edit_plan.json", "edit_plan_approved.json", "agent_log.txt"):
                    fp = root / fn
                    if fp.exists():
                        try: fp.unlink()
                        except Exception: pass
                # Also clear the LangGraph checkpoint thread so the next agent
                # run starts completely fresh with the current file content,
                # not the old image/chapter list stored in the checkpoint.
                try:
                    import sqlite3
                    db_path = config.PROJECT_ROOT / "agent_runs.db"
                    if db_path.exists():
                        conn = sqlite3.connect(str(db_path))
                        for tbl in ("checkpoints", "writes"):
                            conn.execute(f"DELETE FROM {tbl} WHERE thread_id=?", (draft_name,))
                        conn.commit()
                        conn.close()
                except Exception:
                    pass
                st.success("Progress tracker successfully reset.")
                st.toast("Progress reset", icon="🗑️")
                st.rerun()

        if do_img or do_cap:
            st.markdown("<br>", unsafe_allow_html=True)
            steps = []
            if do_img and config.IMAGE_MODE == "flow":
                steps.append("**Sign into Google/Flow** in the Chrome window that opens on the first image run (it then stays logged in).")
            if do_cap:
                steps.append("**Close CapCut** before running — the final step writes the project file (CapCut overwrites drafts if left open).")
            st.info("Before launching:\n\n" + "\n".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))

        st.markdown("<br>", unsafe_allow_html=True)
        _, col_btn1, col_btn2, _ = st.columns([1, 1.5, 0.8, 1])
        with col_btn1:
            start = st.button(
                "Launch Production Agent",
                type="primary",
                use_container_width=True,
                help="Spawns the background automation agent. A console window will launch to run the process."
            )
        with col_btn2:
            if st.button("Refresh", use_container_width=True, key="refresh_state_btn", help="Reload file counts and logs to see progress updates."):
                st.toast("Refreshed", icon="🔄")
                st.rerun()

        if start:
            running_pid = agent_already_running(root)
            if running_pid:
                st.error(
                    f"An agent is **already running** for this episode (PID {running_pid}) — not starting a second one. "
                    "Two agents on the same episode corrupt each other's progress and freeze the pipeline at the "
                    "approval step. Use the running one (watch the status above), or close its console window first."
                )
            else:
                mode_map = {FULL:"both","Voice only":"voice","Images only":"images","CapCut only":"capcut"}
                cmd = [
                    sys.executable, str(config.PROJECT_ROOT / "agent.py"),
                    "--input", st.session_state.input_file_path,
                    "--mode", mode_map[run_mode],
                    "--submit-delay", str(st.session_state.submit_delay),
                    "--download-res", st.session_state.download_res,
                    "--format", st.session_state.get("video_format", "video"),
                    "--gui"
                ]
                flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
                subprocess.Popen(cmd, creationflags=flags, cwd=str(config.PROJECT_ROOT))
                st.success("Background Agent successfully started. Use the **Refresh** button to update stats.")
                st.toast("Agent launched!", icon="🚀")

        # Live terminal log
        log_path = root / config.LOG_FILE
        if log_path.exists():
            st.markdown("<br>", unsafe_allow_html=True)
            st.markdown(
                f"<div class='log-header'><div class='log-title'><i class='fa-solid fa-terminal'></i> Agent Live Output</div><div class='live-dot'>LIVE</div></div>",
                unsafe_allow_html=True
            )
            try:
                raw = log_path.read_text(encoding="utf-8").splitlines()[-150:]
                html_lines = []
                for l in raw:
                    if "[ERROR]" in l: html_lines.append(f"<span class='err'>{l}</span>")
                    elif "[WARN]"  in l: html_lines.append(f"<span class='warn'>{l}</span>")
                    elif "[OK]"    in l: html_lines.append(f"<span class='ok'>{l}</span>")
                    else: html_lines.append(f"<span class='info'>{l}</span>" if "[NODE]" in l else l)
                
                # Render terminal block with macOS window emulator wrapper
                st.markdown(f"""
                <div class="terminal-window">
                    <div class="terminal-titlebar">
                        <div class="terminal-dots">
                            <span class="terminal-dot red"></span>
                            <span class="terminal-dot yellow"></span>
                            <span class="terminal-dot green"></span>
                        </div>
                        <div class="terminal-title">bash - CineFlow Live Output</div>
                    </div>
                    <div class="terminal-log-container">
                        <div class="log-box" id="terminal-log">{"<br>".join(html_lines)}</div>
                    </div>
                </div>
                <script>
                    var log = document.getElementById('terminal-log');
                    if (log) {{ log.scrollTop = log.scrollHeight; }}
                </script>
                """, unsafe_allow_html=True)
            except Exception:
                pass


# ── Tab 3: Results Gallery ──
with tab_results:
    if not st.session_state.parsed:
        empty_state("fa-solid fa-chart-column", "No parsed episode to view", "Load an episode input package in the first tab to view generated audio and image galleries.")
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
                st.markdown(f"""
                <div class="audio-card">
                    <div class="audio-card-header">
                        <span class="audio-card-title"><i class="fa-solid fa-file-audio" style="color: #8b5cf6; margin-right: 6px;"></i>Track: {f.name}</span>
                        <span class="audio-card-meta"><i class="fa-solid fa-database" style="margin-right: 4px;"></i>{f.stat().st_size/1024:.1f} KB</span>
                    </div>
                </div>
                """, unsafe_allow_html=True)
                st.audio(str(f))
        else:
            empty_state("fa-solid fa-microphone-lines", "No voiceover tracks generated yet", "Run the voice pipeline tab or trigger the production agent to generate WAV narration.")

        st.markdown("<br>### 🖼️ Generated Visual Assets", unsafe_allow_html=True)
        if imgs:
            # Interactive hover-zoom layout grid
            cols = st.columns(4)
            for i, f in enumerate(imgs):
                with cols[i % 4]:
                    st.image(str(f), use_container_width=True, caption=f.name)
        else:
            empty_state("fa-solid fa-images", "No generated images found", "Generate images via browser automation to populate the visual library.")

        log_path = root / config.LOG_FILE
        if log_path.exists():
            st.markdown("<br>", unsafe_allow_html=True)
            with st.expander("🪵 Full Pipeline Activity Log", expanded=False):
                st.code(log_path.read_text(encoding="utf-8"), language="text")
