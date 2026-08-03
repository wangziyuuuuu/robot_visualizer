"""Run the complete robot visualizer preprocessing pipeline."""

from __future__ import annotations

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from build_manifest import build_manifest
from build_meta import (
    episode_id_from_raw,
    extract_date,
    get_nested,
    normalize_created_time,
    read_json,
    scan_and_build_all,
    task_info_from_raw,
)
from build_action_series import GRIPPER_SOURCE_DESCRIPTION, build_episode_action
from build_videos import build_episode_videos


VIDEO_NAMES = ["head_left", "head_right", "wrist_left", "wrist_right"]


@dataclass(frozen=True)
class EpisodeJob:
    episode_id: str
    raw_json_path: str
    mcap_path: str
    output_dir: str
    task_id: str
    date: str


def run_all(
    raw_data_dir: str = "raw_data",
    processed_dir: str = "processed",
    visualizer_dir: str = "visualizer",
    workers: int | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    raw_root = Path(raw_data_dir)
    processed_root = Path(processed_dir)

    jobs = discover_episode_jobs(raw_root, processed_root)
    print(f"Discovered {len(jobs)} episode(s).")
    pending_jobs, complete_jobs = partition_heavy_jobs(jobs, overwrite=overwrite)
    print(f"Heavy processing needed: {len(pending_jobs)} episode(s).")
    print(f"Already complete: {len(complete_jobs)} episode(s).")

    run_episode_jobs(
        jobs=pending_jobs,
        workers=workers,
        overwrite=overwrite,
    )

    print("Building meta.json files...")
    meta_summary = scan_and_build_all(raw_data_dir, processed_dir)

    print("Building frontend manifests...")
    manifest = build_manifest(processed_dir, visualizer_dir)

    summary = {
        "episodes": len(jobs),
        "heavy_processing_needed": len(pending_jobs),
        "already_complete": len(complete_jobs),
        "meta": meta_summary,
        "manifest_tasks": len(manifest.get("tasks", [])),
    }
    print("Pipeline summary:")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def discover_episode_jobs(
    raw_root: Path,
    processed_root: Path,
) -> list[EpisodeJob]:
    jobs: list[EpisodeJob] = []

    for raw_json_path in sorted(raw_root.glob("*.json")):
        if raw_json_path.name.startswith("."):
            continue
        raw_meta = read_json(raw_json_path)
        episode_id = episode_id_from_raw(raw_json_path, raw_meta)
        created_time = normalize_created_time(
            get_nested(raw_meta, "bag_info", "created_time", default="")
        )
        date = extract_date(created_time)
        task = task_info_from_raw(raw_meta)
        mcap_path = find_episode_mcap(raw_root, episode_id, raw_meta)
        if mcap_path is None:
            print(f"WARNING: {episode_id} missing mcap file, skipping heavy processing.")
            continue

        output_dir = processed_root / "tasks" / task.task_id / date / episode_id
        jobs.append(
            EpisodeJob(
                episode_id=episode_id,
                raw_json_path=str(raw_json_path),
                mcap_path=str(mcap_path),
                output_dir=str(output_dir),
                task_id=task.task_id,
                date=date,
            )
        )

    return jobs


def partition_heavy_jobs(
    jobs: list[EpisodeJob],
    overwrite: bool,
) -> tuple[list[EpisodeJob], list[EpisodeJob]]:
    if overwrite:
        return jobs, []

    pending_jobs: list[EpisodeJob] = []
    complete_jobs: list[EpisodeJob] = []
    for job in jobs:
        if heavy_outputs_complete(Path(job.output_dir)):
            complete_jobs.append(job)
        else:
            pending_jobs.append(job)
    return pending_jobs, complete_jobs


def heavy_outputs_complete(output_dir: Path) -> bool:
    expected_paths = [
        output_dir / "action.json",
        output_dir / "thumb.mp4",
        *[
            output_dir / "videos" / f"{video_name}.mp4"
            for video_name in VIDEO_NAMES
        ],
    ]
    if not all(path.is_file() and path.stat().st_size > 0 for path in expected_paths):
        return False
    try:
        action = read_json(output_dir / "action.json")
    except Exception:
        return False
    return action.get("gripper_source") == GRIPPER_SOURCE_DESCRIPTION


def find_episode_mcap(
    raw_root: Path,
    episode_id: str,
    raw_meta: dict[str, Any],
) -> Path | None:
    candidates = [
        raw_root / episode_id / f"{episode_id}.mcap",
        raw_root / f"{episode_id}.mcap",
    ]
    bag_name = str(get_nested(raw_meta, "bag_info", "bag_name", default=""))
    if bag_name:
        candidates.extend(
            [
                raw_root / episode_id / bag_name,
                raw_root / bag_name,
            ]
        )

    for candidate in candidates:
        if candidate.exists():
            return candidate
    matches = sorted(raw_root.glob(f"**/{episode_id}.mcap"))
    return matches[0] if matches else None


def run_episode_jobs(
    jobs: list[EpisodeJob],
    workers: int | None,
    overwrite: bool,
) -> None:
    if not jobs:
        print("No episodes need video/action processing.")
        return
    worker_count = workers or min(len(jobs), max(1, (os.cpu_count() or 2) - 1))
    print(f"Processing videos and actions with {worker_count} worker(s).")

    failures: list[tuple[str, str]] = []
    with ProcessPoolExecutor(max_workers=worker_count) as executor:
        future_to_job = {
            executor.submit(process_episode_job, job, overwrite): job
            for job in jobs
        }
        completed = 0
        for future in as_completed(future_to_job):
            completed += 1
            job = future_to_job[future]
            try:
                future.result()
                print(f"[episode {completed}/{len(jobs)}] done: {job.episode_id}")
            except Exception as exc:
                failures.append((job.episode_id, str(exc)))
                print(f"[episode {completed}/{len(jobs)}] FAILED: {job.episode_id}: {exc}")

    if failures:
        lines = "\n".join(f"  - {episode_id}: {error}" for episode_id, error in failures)
        raise RuntimeError(f"{len(failures)} episode(s) failed:\n{lines}")


def process_episode_job(
    job: EpisodeJob,
    overwrite: bool,
) -> None:
    Path(job.output_dir).mkdir(parents=True, exist_ok=True)
    print(f"Processing {job.episode_id} -> {job.output_dir}")
    build_episode_videos(job.mcap_path, job.output_dir, overwrite=overwrite)
    build_episode_action(job.mcap_path, job.output_dir, overwrite=overwrite)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run videos, action, meta, and manifest generation end to end."
    )
    parser.add_argument("--raw-data", default="raw_data")
    parser.add_argument("--processed", default="processed")
    parser.add_argument("--visualizer", default="visualizer")
    parser.add_argument("--workers", type=int, default=None)
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    run_all(
        raw_data_dir=args.raw_data,
        processed_dir=args.processed,
        visualizer_dir=args.visualizer,
        workers=args.workers,
        overwrite=args.overwrite,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
