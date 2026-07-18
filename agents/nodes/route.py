"""route_node — reads settings.mode and decides which node(s) to visit first.

Modes:
  "both"   -> voice + images run CONCURRENTLY. LangGraph's fan-out (a
              conditional-edge router returning a list of node names) runs
              them in real parallel threads and joins naturally wherever
              their chains reconverge (both eventually reach transcribe_node)
              — verified directly, no manual threading needed.
  "voice"  -> voice only.
  "images" -> image generation only, single browser instance.
  "capcut" -> transcribe_node only (skip voice + images, just rebuild CapCut).
"""

from __future__ import annotations

from agents.state import AgentState


# ── Node ─────────────────────────────────────────────────────────────────────

def route_node(state: AgentState) -> dict:
    # Reset the two branch-result keys at the START of every run. The
    # concurrent voice/image join gate (see check_voice_done/check_images_ok)
    # decides "has my sibling branch finished YET, this run?" by looking at
    # whether the sibling's results are present + terminal. On a resumed or
    # re-run episode the checkpointer still holds the PREVIOUS run's
    # voice_results/image_results, which would make the gate think the sibling
    # already finished before it has even started — letting BOTH branches
    # march into transcribe_node in different supersteps, firing it twice and
    # colliding on current_phase. Clearing them here makes the gate reflect
    # only this run's progress. (voice_node/image_verify_node recompute these
    # from disk every run, so nothing is lost.)
    return {"current_phase": "route", "voice_results": None, "image_results": None}


def noop_node(state: AgentState) -> dict:
    """Dead-end target for a branch that finished before its sibling (voice
    vs. images, in "both" mode). See check_voice_done/check_images_ok —
    whichever branch finishes LAST is the one that actually proceeds to
    transcribe_node, so the other one just stops here."""
    return {}


# Every node name decide_first_phase might ever return — passed to
# add_conditional_edges so LangGraph can validate the graph structure even
# though the actual returned subset varies per run.
ALL_ROUTE_TARGETS = ["voice_node", "transcribe_node", "image_node"]


# ── Conditional edge function ─────────────────────────────────────────────────

def decide_first_phase(state: AgentState) -> list[str]:
    """Return the concrete node name(s) to fan out to after routing."""
    mode = (state.get("settings") or {}).get("mode", "both")
    if mode == "both":
        return ["voice_node", "image_node"]
    if mode == "voice":
        return ["voice_node"]
    if mode == "images":
        return ["image_node"]
    if mode == "capcut":
        return ["transcribe_node"]
    return ["voice_node"]


# ── Voice / image retry limits ────────────────────────────────────────────────

MAX_VOICE_RETRIES = 3
MAX_IMAGE_RETRIES = 3


def _voice_terminal(state: AgentState) -> bool:
    """True once the voice branch has reached a FINAL state this run — it has
    produced results AND is not about to retry (no failures, or retries
    exhausted). Just "results present" is not enough: mid-retry, voice_results
    is present but stale, and the image branch must keep waiting rather than
    race ahead to transcribe_node."""
    results = state.get("voice_results")
    if results is None:
        return False
    failed = results.get("failed", [])
    retries = state.get("voice_retry_count", 0)
    return not (failed and retries < MAX_VOICE_RETRIES)


def _image_terminal(state: AgentState) -> bool:
    """Mirror of _voice_terminal for the image branch."""
    results = state.get("image_results")
    if results is None:
        return False
    failed = results.get("failed", [])
    retries = state.get("image_retry_count", 0)
    return not (failed and retries < MAX_IMAGE_RETRIES)


# ── Voice check ───────────────────────────────────────────────────────────────

def check_voice_done(state: AgentState) -> str:
    results   = state.get("voice_results") or {}
    failed    = results.get("failed", [])
    retries   = state.get("voice_retry_count", 0)

    if failed and retries < MAX_VOICE_RETRIES:
        return "retry"
    # Voice branch is finished (successfully, or retries exhausted — errors
    # already logged either way). In "both" mode, voice_node's path to
    # transcribe_node is structurally shorter than the image branch's (which
    # detours through image_verify_node) — retries on either branch make the
    # two paths' lengths unpredictable relative to each other, so whichever
    # branch finishes first must NOT proceed to transcribe_node yet, or it
    # fires a second time when the slower branch arrives (colliding with
    # whatever that first, premature run already triggered downstream).
    # Route to a dead end instead; the branch that finishes LAST sees its
    # sibling already terminal (see _image_terminal) and is the one to proceed.
    mode = (state.get("settings") or {}).get("mode", "both")
    if mode == "both" and not _image_terminal(state):
        return "wait_for_images"
    return "done"


# ── Image check ───────────────────────────────────────────────────────────────

def check_images_ok(state: AgentState) -> str:
    results  = state.get("image_results") or {}
    failed   = results.get("failed", [])
    retries  = state.get("image_retry_count", 0)

    if failed and retries < MAX_IMAGE_RETRIES:
        return "retry"
    # See check_voice_done's comment — same asymmetric-path reasoning, mirrored.
    mode = (state.get("settings") or {}).get("mode", "both")
    if mode == "both" and not _voice_terminal(state):
        return "wait_for_voice"
    return "ok"


# ── Plan validation check ─────────────────────────────────────────────────────

MAX_PLAN_RETRIES = 1  # retry once with a corrective note, then hard-stop


def check_plan_valid(state: AgentState) -> str:
    edit_plan  = state.get("edit_plan")
    violations = state.get("plan_violations", [])
    retries    = state.get("plan_retry_count", 0)

    if edit_plan is None:
        # LLM invocation itself failed (exception path) — already recorded in
        # state["errors"]; no point retrying via this loop.
        return "hard_stop"
    if not violations:
        return "valid"
    if retries < MAX_PLAN_RETRIES:
        return "retry"
    return "hard_stop"
