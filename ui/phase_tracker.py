"""phase_tracker.py — renders a live phase progress stepper
for the automation pipeline in Streamlit.
"""

from __future__ import annotations

import streamlit as st

PHASES = [
    ("parse",      "Parse",       "📄"),
    ("voice",      "Voice",       "🎙️"),
    ("images",     "Images",      "🖼️"),
    ("transcribe", "Transcribe",  "🎤"),
    ("align",      "Align",       "📐"),
    ("plan",       "Plan",        "🤖"),
    ("build",      "Build",       "🔨"),
    ("done",       "Done",        "✅"),
]

_PHASE_ORDER = {k: i for i, (k, _, _) in enumerate(PHASES)}

def render_phase_tracker(current_phase: str | None) -> None:
    """Render horizontal phase stepper with custom HTML classes."""
    st.markdown("#### Pipeline Execution Stepper")

    current_idx = _PHASE_ORDER.get(current_phase or "parse", 0)
    
    # Calculate percentage line fill
    total_steps = len(PHASES)
    if total_steps > 1:
        line_fill_pct = (current_idx / (total_steps - 1)) * 100
    else:
        line_fill_pct = 0

    # Build Stepper HTML without leading indentation to prevent markdown parser code-block bugs
    stepper_html = (
        f'<div class="stepper-container">'
        f'<div class="stepper-line">'
        f'<div class="stepper-line-fill" style="width: {line_fill_pct}%;"></div>'
        f'</div>'
    )

    for i, (key, label, emoji) in enumerate(PHASES):
        step_class = ""
        circle_content = str(i + 1)
        
        if i < current_idx:
            step_class = "completed"
            circle_content = "✓"
        elif i == current_idx:
            step_class = "active"
            circle_content = emoji
        else:
            step_class = "pending"
            circle_content = emoji

        stepper_html += (
            f'<div class="stepper-step {step_class}">'
            f'<div class="stepper-circle">{circle_content}</div>'
            f'<div class="stepper-label">{label}</div>'
            f'</div>'
        )

    stepper_html += '</div>'
    
    st.markdown(stepper_html, unsafe_allow_html=True)
    st.markdown("<br>", unsafe_allow_html=True)
