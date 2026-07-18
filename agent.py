"""agent.py — LangGraph Orchestrator CLI.

Runs the CineFlow production pipeline via the compiled StateGraph.
Supports two approval modes:
  1. CLI Mode (Default): Prints the plan and prompts [y/N] in the console.
  2. GUI Mode (--gui): Saves edit_plan.json and waits for edit_plan_approved.json.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

# UTF-8 safety on Windows console
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except AttributeError:
        pass

# Make sure project root is on the path
sys.path.insert(0, str(Path(__file__).parent))

import config
from agents.graph import build_graph
from core import identity
from core.logger import AgentLogger as Logger


def parse_args():
    p = argparse.ArgumentParser(description="CineFlow production agent (LangGraph)")
    p.add_argument("--input",        required=True, help="Path to master input .txt file")
    p.add_argument("--mode",         default="both", choices=["both", "voice", "images", "capcut"])
    p.add_argument("--voice",        default=config.VOICE_NAME)
    p.add_argument("--submit-delay", type=int, default=config.FLOW_SUBMIT_DELAY)
    p.add_argument("--download-res", default=config.FLOW_DOWNLOAD_RES)
    p.add_argument("--format",       default="", choices=["", "video", "shorts"],
                   help="Output format: shorts = vertical 9:16 (~<=70s). Empty = use the input file's FORMAT: line, else video.")
    p.add_argument("--gui",          action="store_true", help="Wait for Streamlit approval file")
    return p.parse_args()


def _clear_checkpoint_thread(thread_id: str, logger) -> bool:
    """Delete a thread's checkpoints from agent_runs.db so the pipeline can
    rerun fresh. Used as self-healing when a thread's checkpoint chain is
    unresumable (e.g. forked by concurrent agent processes before the
    single-instance lock existed — resuming such a chain re-arms the approval
    breakpoint forever). Safe: all heavy artifacts (voice, images,
    transcript.json) live on disk and are skipped/reused on the fresh run."""
    import sqlite3
    try:
        conn = sqlite3.connect("agent_runs.db")
        for tbl in ("checkpoints", "writes"):
            conn.execute(f"DELETE FROM {tbl} WHERE thread_id=?", (thread_id,))
        conn.commit()
        conn.close()
        return True
    except Exception as exc:
        logger.error(f"Could not clear checkpoint thread {thread_id}: {exc}")
        return False


def _checkpoint_artifacts_missing(episode_root: Path, checkpoint_mode: str) -> list[str]:
    """Names of on-disk artifacts a resumable checkpoint depends on that are
    currently missing. The checkpoint always parks at
    interrupt_before=["capcut_build_node"] — i.e. transcribe/align/capcut_plan
    have all already run and written their outputs to disk by the time a
    thread has ``next``, in EVERY mode (see agents/nodes/route.py:
    decide_first_phase — "voice"/"images"/"capcut" modes still route through
    to transcribe_node, not just "both"). If the user manually deletes one of
    those outputs (e.g. transcript.json) and re-runs, resuming the checkpoint
    as-is would skip straight past the now-missing step, since a resumed node
    never re-executes — only re-reading raw_text's hash (the pre-existing
    guard) can't catch this. Used to decide whether a "resume" must instead be
    a full restart; safe and cheap either way because every phase's own node
    already skips real work per already-present file (see
    _clear_checkpoint_thread's docstring).

    ``checkpoint_mode`` is the mode the CHECKPOINT was originally created
    with (settings.mode from checkpoint state, not this invocation's --mode —
    resuming skips route_node, so it's the checkpoint's own mode that decided
    whether voice/images were ever meant to exist for this run). Only check
    voice/images for the phases that mode actually generates, so a legitimate
    "voice-only" or "images-only" staged run isn't flagged as stale just for
    not having the other one yet."""
    episode_root = Path(episode_root)
    missing = []
    if checkpoint_mode in ("both", "voice", "capcut") and not any((episode_root / "voice").glob("*.wav")):
        missing.append("voice/*.wav")
    if checkpoint_mode in ("both", "images", "capcut"):
        images_dir = episode_root / "images"
        if not images_dir.exists() or not any(images_dir.iterdir()):
            missing.append("images/*")
    if not (episode_root / "transcript.json").exists():
        missing.append("transcript.json")
    # edit_plan.json is renamed to edit_plan_used.json the instant the plan is
    # approved (wait_for_approval_and_apply), *before* capcut_build_node
    # actually runs — so a crash in that window is a legitimate, resumable
    # state with edit_plan_used.json present and edit_plan.json gone. Either
    # file counts as "the plan still exists"; only having NEITHER means the
    # user deleted it (or its used-copy) to force a fresh plan.
    if not (episode_root / "edit_plan.json").exists() and not (episode_root / "edit_plan_used.json").exists():
        missing.append("edit_plan.json")
    return missing


def _pid_running(pid: int) -> bool:
    """True if a process with this PID is currently alive (Windows).
    NOTE: do NOT use os.kill(pid, 0) for this on Windows — it TERMINATES
    the target process instead of probing it."""
    try:
        out = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
            capture_output=True, text=True, timeout=10,
        ).stdout
        return str(pid) in out
    except Exception:
        return False  # can't verify -> assume dead rather than deadlock forever


def acquire_single_instance_lock(episode_root: Path, logger) -> Path | None:
    """One agent per episode, enforced via a PID lock file.

    Root-caused from ep5's real logs: every 'Launch Production Agent' click
    spawned ANOTHER agent process, none exited, and several ended up parked at
    the approval interrupt simultaneously — all watching the same approval
    file and all writing to the same LangGraph checkpoint thread. Concurrent
    writers fork the checkpoint chain, so each process's resume lands on a
    checkpoint it didn't park at, the static breakpoint re-arms, and the run
    loops forever at '__interrupt__' without ever building. A per-episode
    lock makes that whole failure class impossible."""
    lock_file = episode_root / "agent.lock"
    if lock_file.exists():
        try:
            old_pid = int(lock_file.read_text(encoding="utf-8").strip())
        except Exception:
            old_pid = None
        if old_pid and old_pid != os.getpid() and _pid_running(old_pid):
            logger.error(
                f"Another agent (PID {old_pid}) is already running for this episode. "
                "Running two at once corrupts the pipeline's checkpoint state — this one will exit. "
                "Use the already-running agent, or close it first."
            )
            return None
        # stale lock from a dead process — take it over
    lock_file.write_text(str(os.getpid()), encoding="utf-8")
    return lock_file


def main():
    args = parse_args()

    # Load file to get episode number for thread routing
    from core.parser import parse_input_file
    try:
        _, _, meta = parse_input_file(args.input)
    except Exception as exc:
        print(f"Error parsing input file: {exc}")
        sys.exit(1)

    # Explicit CLI flag wins; otherwise the input file's FORMAT: line; else video.
    video_format = args.format or meta.get("format", "video")
    # Push the override back into meta BEFORE deriving identity so the lock
    # file, checkpoint thread_id, episode_root, and draft name all agree.
    meta["format"] = video_format
    episode_root = identity.episode_root(meta)
    episode_root.mkdir(parents=True, exist_ok=True)

    logger = Logger(episode_root / "agent_log.txt")
    logger.info("Initializing LangGraph CineFlow Agent...")

    lock_file = acquire_single_instance_lock(episode_root, logger)
    if lock_file is None:
        sys.exit(2)

    try:
        _run_pipeline(args, episode_root, meta, video_format, logger)
    finally:
        try:
            lock_file.unlink()
        except Exception:
            pass


def _run_pipeline(args, episode_root: Path, meta: dict, video_format: str, logger) -> None:
    # Build the graph
    graph = build_graph()

    # Setup thread config for sqlite checkpointing. The thread_id MUST include
    # channel_dir, not just the episode number: two different channels/projects
    # can both have an "ep5" (confirmed on this machine), and a bare
    # f"ep{episode_num}" thread_id would let them silently share/overwrite the
    # same LangGraph checkpoint. identity.thread_id() also carries the _short
    # suffix so shorts and long-form never share a thread.
    thread_id = identity.thread_id(meta)
    thread_config = {"configurable": {"thread_id": thread_id}}

    # Prepare settings dict matching state.py structure
    settings = {
        "mode":         args.mode,
        "voice":        args.voice,
        "submit_delay": args.submit_delay,
        "download_res": args.download_res,
        "format":       video_format,   # "video" (16:9) or "shorts" (9:16, ~<=70s)
    }

    # Initial state input
    with open(args.input, "r", encoding="utf-8") as f:
        raw_text = f.read()

    initial_state = {
        "raw_text":          raw_text,
        "input_path":        args.input,
        "settings":          settings,
        "current_phase":     "parse",
        "voice_retry_count": 0,
        "image_retry_count": 0,
        "errors":            [],
    }

    approved_file = episode_root / "edit_plan_approved.json"

    # If this thread already has checkpointed progress (this episode's
    # pipeline was already running and the PROCESS died/was closed — e.g.
    # after reaching the approval interrupt), do NOT seed the graph with the
    # full initial_state again. Confirmed by direct testing: feeding a fresh
    # process's graph.stream() the full initial state on an existing thread
    # restarts the ENTIRE pipeline from parse_node — re-checking voice/images,
    # re-transcribing the whole episode via Whisper, and re-invoking the
    # Senior Editor LLM to generate a BRAND NEW EditPlan that silently
    # replaces (and discards) anything already approved. Passing None instead
    # resumes exactly where the checkpoint left off, with zero wasted rework.
    existing_state = graph.get_state(thread_config)
    resuming = bool(existing_state.next)

    if resuming:
        # Guard against stale-content resume: if the input file has changed
        # since the checkpoint was written (user pasted new script/prompts),
        # the checkpoint's images/chapters are wrong. Detect this by comparing
        # a hash of the current raw_text against what the checkpoint stored.
        from core.progress import content_hash
        current_hash = content_hash(raw_text)
        ckpt_hash     = content_hash(existing_state.values.get("raw_text", ""))
        stale_reason = None
        if current_hash != ckpt_hash:
            stale_reason = (
                f"input file content changed since the last checkpoint "
                f"(hash {ckpt_hash[:8]} → {current_hash[:8]})"
            )
        else:
            # The hash matching only proves the SCRIPT is unchanged — it says
            # nothing about whether the files that script's earlier phases
            # already produced (voice, images, transcript.json, edit_plan.json)
            # are still on disk. A resumed checkpoint never re-executes an
            # already-completed node, so if the user manually deleted one of
            # those outputs to force a redo, silently resuming would skip
            # straight past it. Catch that here instead of trusting the
            # checkpoint blindly.
            ckpt_mode = (existing_state.values.get("settings") or {}).get("mode", "both")
            missing = _checkpoint_artifacts_missing(episode_root, ckpt_mode)
            if missing:
                stale_reason = f"expected file(s) missing on disk: {', '.join(missing)}"

        if stale_reason:
            logger.info(
                f"Checkpoint is stale ({stale_reason}) — "
                "clearing it and restarting from scratch. Any phase whose output is "
                "still present on disk (voice/images/transcript) will be skipped "
                "automatically by its own node, so this is cheap, not a full redo."
            )
            _clear_checkpoint_thread(thread_id, logger)
            # Re-fetch state so resuming = False on the next block
            existing_state = graph.get_state(thread_config)
            resuming = False
        else:
            logger.info(f"Thread {thread_id} already has in-progress state (next: {existing_state.next}) — resuming instead of restarting from scratch.")
            # A pending approval written before this process existed (or before a
            # previous process could consume it) is legitimate and must be kept.

    if not resuming:
        # Fresh thread — any leftover approval file is stale (from a fully
        # completed earlier run of this same episode). Clear it.
        if approved_file.exists():
            try: approved_file.unlink()
            except Exception: pass

    logger.info(f"Starting graph stream for thread: {thread_id}")

    def wait_for_approval_and_apply(current_state) -> None:
        """Block until the plan is approved (Streamlit file or CLI prompt),
        then write it into graph state as capcut_plan_node's output and mark
        the plan file consumed. Exits the process on rejection/failure."""
        edit_plan = current_state.values.get("edit_plan")
        if not edit_plan:
            logger.error("No EditPlan found in state at pause point.")
            sys.exit(1)

        if args.gui:
            logger.info(f"Streamlit Mode: Watching for {approved_file.name}...")
            while not approved_file.exists():
                time.sleep(1)
            logger.info("Approved plan detected from Streamlit!")
            # app.py now writes this file atomically (temp file + os.replace),
            # so it should never be observable half-written — but retry a
            # few times anyway as defense-in-depth (e.g. a transient Windows
            # antivirus scan lock on a freshly-created file) rather than
            # aborting the whole run on the first read hiccup.
            approved_plan = None
            for attempt in range(5):
                try:
                    with approved_file.open(encoding="utf-8") as f:
                        approved_plan = json.load(f)
                    break
                except Exception as exc:
                    if attempt == 4:
                        logger.error(f"Failed to load approval file after retries: {exc}")
                        sys.exit(1)
                    logger.warn(f"Approval file not readable yet ({exc}) — retrying...")
                    time.sleep(1)
            try:
                approved_file.unlink()
            except Exception:
                pass
        else:
            print("\n" + "=" * 60)
            print("📋 SENIOR CAPCUT EDITOR'S PLAN")
            print("=" * 60)
            print(f"Strategy: {edit_plan.get('editor_brief', 'None')}\n")
            print(f"Zooms planned:  {len(edit_plan.get('image_zooms', []))}")
            print(f"Transitions:    {len(edit_plan.get('transitions', []))}")
            print(f"Text Overlays:  {len(edit_plan.get('text_overlays', []))}")
            print("=" * 60)
            ans = input("Approve and build this plan? [y/N]: ").strip().lower()
            if ans != "y":
                logger.info("Plan rejected. Exiting.")
                sys.exit(0)
            approved_plan = edit_plan

        # Apply the approved plan AS capcut_plan_node's output so the graph
        # position stays exactly at the breakpoint (the documented pattern
        # for editing state at an interrupt).
        graph.update_state(thread_config, {"edit_plan": approved_plan}, as_node="capcut_plan_node")

        # Mark the plan consumed so the Streamlit UI stops showing the
        # approval panel/"paused" banner for a plan that was already approved.
        # Kept as *_used.json for audit; a re-plan writes a fresh edit_plan.json.
        try:
            plan_file = episode_root / "edit_plan.json"
            if plan_file.exists():
                used_file = episode_root / "edit_plan_used.json"
                if used_file.exists():
                    used_file.unlink()
                plan_file.rename(used_file)
        except Exception as exc:
            logger.warn(f"Could not mark edit_plan.json as used: {exc}")

    # Run the graph
    state = initial_state
    just_approved = False      # approval already applied this session — if the
                               # breakpoint re-arms, resume again instead of
                               # waiting for another approval file
    reinterrupt_streak = 0
    attempted_thread_reset = False  # one-shot self-heal for unresumable threads

    # CRITICAL pre-stream gate, verified against a real checkpoint harness: a
    # restarted process calling stream(None) on a thread parked at the
    # capcut_build_node breakpoint SKIPS the breakpoint and builds immediately
    # — with the UNAPPROVED plan. So when this process wakes up onto a parked
    # thread, the approval must be collected BEFORE the first stream call.
    if resuming and "capcut_build_node" in (existing_state.next or ()):
        logger.info("⏸️ Resumed onto a pipeline already awaiting EditPlan approval.")
        wait_for_approval_and_apply(existing_state)
        just_approved = True
        logger.info("Resuming pipeline with approved EditPlan...")

    while True:
        # stream_mode="updates" streams dicts containing updates from each node
        event_stream = graph.stream(
            None if resuming else state,
            config=thread_config,
            stream_mode="updates"
        )

        try:
            for event in event_stream:
                for node_name, node_update in event.items():
                    if node_name.startswith("__"):
                        # "__interrupt__" etc. — engine events, not real nodes;
                        # the pause itself is logged explicitly below.
                        continue
                    # Print node execution status
                    logger.info(f"[NODE] Entered {node_name}")
                    # LangGraph's "updates" stream reports a node's entry as None
                    # (not {}) when it returned a completely empty dict — e.g. an
                    # image worker with nothing to generate. Guard against that.
                    if node_update and "errors" in node_update and node_update["errors"]:
                        for err in node_update["errors"]:
                            logger.error(f"Node Error: {err}")
        except Exception as exc:
            logger.error(f"Graph execution interrupted by error: {exc}")
            sys.exit(1)

        # Get current state to see if we hit an interrupt
        current_state = graph.get_state(thread_config)

        # Check if we are waiting at the interrupt_before="capcut_build_node"
        if current_state.next and "capcut_build_node" in current_state.next:
            if just_approved:
                # The approval is ALREADY in state; the static breakpoint just
                # re-armed (update_state creates a new checkpoint, and LangGraph
                # can re-interrupt before the still-pending node). Resume again
                # without demanding a fresh approval — with a cap so a genuinely
                # stuck graph fails loudly instead of looping forever (which is
                # exactly what ep5 did: an endless approve→interrupt→approve
                # cycle that never reached capcut_build_node).
                reinterrupt_streak += 1
                if reinterrupt_streak > 5:
                    # This thread's checkpoint chain is unresumable — seen in
                    # practice on threads forked by multiple concurrent agent
                    # processes (pre-lock). Self-heal: wipe the thread and
                    # rerun fresh in this same process. Cheap, because all
                    # completed work (voice, images, transcript.json) is
                    # cached on disk and gets skipped; only the Senior Editor
                    # plan is regenerated, needing one more approval.
                    if not attempted_thread_reset and _clear_checkpoint_thread(thread_id, logger):
                        logger.warn(
                            "Checkpoint thread is unresumable (breakpoint re-arms on every resume) — "
                            "cleared it and rerunning fresh. Completed voice/images/transcription are cached "
                            "on disk and will be skipped; a new EditPlan will be generated for approval."
                        )
                        attempted_thread_reset = True
                        resuming = False
                        just_approved = False
                        reinterrupt_streak = 0
                        state = initial_state
                        continue
                    logger.error("Breakpoint keeps re-arming after approval — aborting to avoid an infinite loop.")
                    sys.exit(1)
                logger.info("Breakpoint re-armed after approval — resuming again (no new approval needed).")
                resuming = True
                continue

            logger.info("⏸️ Pipeline paused: Awaiting EditPlan approval.")
            wait_for_approval_and_apply(current_state)
            just_approved = True
            resuming = True
            logger.info("Resuming pipeline with approved EditPlan...")
            continue
        else:
            # Graph finished naturally
            break

    logger.success("Agent process completed successfully.")


if __name__ == "__main__":
    main()
