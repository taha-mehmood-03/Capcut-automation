"""check_progress.py — print a status summary (done vs. pending) for an
episode without running the full pipeline.

Answers "which chapters/images have already been done and will be skipped
on resume?" directly from progress.json + the input file's chapter/image
list — the same check voice_node/image workers use internally, exposed here
so you can check it anytime.

Usage:
    python check_progress.py --input templates/_uploaded_input.txt
"""
from __future__ import annotations

import argparse

from core import identity
from core.parser import parse_input_file
from core.progress import ProgressTracker


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", required=True, help="Path to the master input .txt file")
    args = ap.parse_args()

    chapters, images, meta = parse_input_file(args.input)
    episode_root = identity.episode_root(meta)

    print(f"Episode: {episode_root}")
    if not episode_root.exists():
        print("(no output directory yet — nothing has been generated for this episode)")
        return

    progress = ProgressTracker(episode_root / "progress.json")
    print(progress.summarize(chapters, images))


if __name__ == "__main__":
    main()
