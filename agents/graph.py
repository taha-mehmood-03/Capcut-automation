"""build_graph() — assembles and compiles the LangGraph pipeline.

Topology:
  parse → route → [voice loop] CONCURRENTLY WITH [single-browser image loop] → transcribe → align
       → capcut_plan → [validate: valid/retry-once/hard-stop]
       → [INTERRUPT for user approval] → capcut_build → report → END

For mode "both", route_node fans out to voice_node AND image_node at once —
LangGraph runs fan-out branches in real concurrent threads (verified
directly), and both chains rejoin naturally at transcribe_node once whichever
branches were actually triggered complete. Images are generated sequentially
within image_node, one browser instance, no worker sharding.

The SQLite checkpointer persists full state to agent_runs.db so a crash
at any point can be resumed without redoing previous phases.
"""

from __future__ import annotations

from langgraph.graph import END, StateGraph
from langgraph.checkpoint.sqlite import SqliteSaver

from agents.state import AgentState
from agents.nodes import (
    align,
    capcut_build,
    capcut_plan,
    images,
    parse,
    report,
    route,
    transcribe,
    voice,
)


def build_graph():
    g = StateGraph(AgentState)

    # ── Register nodes ────────────────────────────────────────────────────────
    g.add_node("parse_node",         parse.parse_node)
    g.add_node("route_node",         route.route_node)
    g.add_node("voice_node",         voice.voice_node)
    g.add_node("voice_retry_node",   voice.voice_retry_node)
    g.add_node("image_node",         images.image_node)
    g.add_node("image_verify_node",  images.image_verify_node)
    g.add_node("image_retry_node",   images.image_retry_node)
    g.add_node("voice_wait_node",    route.noop_node)
    g.add_node("images_wait_node",   route.noop_node)
    g.add_node("transcribe_node",    transcribe.transcribe_node)
    g.add_node("align_node",         align.align_node)
    g.add_node("capcut_plan_node",       capcut_plan.capcut_plan_node)
    g.add_node("capcut_plan_retry_node", capcut_plan.capcut_plan_retry_node)
    g.add_node("capcut_build_node",      capcut_build.capcut_build_node)
    g.add_node("report_node",            report.report_node)

    # ── Entry ─────────────────────────────────────────────────────────────────
    g.set_entry_point("parse_node")
    g.add_edge("parse_node", "route_node")

    # ── Route: fan out to voice/image node(s) based on mode ───────────────────
    # decide_first_phase returns concrete node names directly (not abstract
    # labels needing translation), including a LIST for concurrent fan-out —
    # so no path_map is passed, just the full set of possible destinations.
    g.add_conditional_edges("route_node", route.decide_first_phase, route.ALL_ROUTE_TARGETS)

    # ── Voice retry loop — "done" goes straight to transcribe_node (used to
    #    force voice → image sequencing; images run concurrently instead).
    #    In "both" mode, voice's path to transcribe_node is structurally
    #    shorter than the image branch's (which detours through
    #    image_verify_node); whichever branch finishes first routes to a
    #    dead-end wait node instead of transcribe_node, so it doesn't fire a
    #    second, colliding invocation once the slower branch also arrives —
    #    see route.check_voice_done/check_images_ok. ─────────────────────────
    g.add_conditional_edges("voice_node", route.check_voice_done, {
        "done":            "transcribe_node",
        "retry":           "voice_retry_node",
        "wait_for_images": "voice_wait_node",
    })
    g.add_edge("voice_retry_node", "voice_node")

    # ── Single-browser image generation, then verify ──────────────────────────
    g.add_edge("image_node",         "image_verify_node")
    g.add_conditional_edges("image_verify_node", route.check_images_ok, {
        "ok":            "transcribe_node",
        "retry":         "image_retry_node",
        "wait_for_voice": "images_wait_node",
    })
    g.add_edge("image_retry_node",   "image_verify_node")

    # ── CapCut pipeline: timing → plan → [validate/retry] → [PAUSE] → build → report ──
    g.add_edge("transcribe_node",    "align_node")
    g.add_edge("align_node",         "capcut_plan_node")
    g.add_conditional_edges("capcut_plan_node", route.check_plan_valid, {
        "valid":     "capcut_build_node",  # interrupt fires here
        "retry":     "capcut_plan_retry_node",
        "hard_stop": "report_node",
    })
    g.add_edge("capcut_plan_retry_node", "capcut_plan_node")
    g.add_edge("capcut_build_node",  "report_node")
    g.add_edge("report_node",        END)

    # ── Compile with SQLite checkpointer + human-in-the-loop interrupt ────────
    import sqlite3
    conn = sqlite3.connect("agent_runs.db", check_same_thread=False)
    checkpointer = SqliteSaver(conn)
    return g.compile(
        checkpointer=checkpointer,
        interrupt_before=["capcut_build_node"],
    )
