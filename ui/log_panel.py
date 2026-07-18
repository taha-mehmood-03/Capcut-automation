"""log_panel.py — live scrolling log panel for Streamlit.
Keeps the last N lines and renders them in a styled code block.
"""

from __future__ import annotations

import streamlit as st

MAX_LINES = 200


def append_log(line: str) -> None:
    """Append a line to the session log buffer."""
    if "log_lines" not in st.session_state:
        st.session_state.log_lines = []
    st.session_state.log_lines.append(line)
    if len(st.session_state.log_lines) > MAX_LINES:
        st.session_state.log_lines = st.session_state.log_lines[-MAX_LINES:]


def render_log_panel(container=None) -> None:
    """Render the log panel in the given container (or st directly)."""
    target = container or st
    lines  = st.session_state.get("log_lines", [])
    if lines:
        target.code("\n".join(lines), language="")
    else:
        target.caption("Logs will appear here once the pipeline starts.")
