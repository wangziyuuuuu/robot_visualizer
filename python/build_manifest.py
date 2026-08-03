"""Build frontend manifests from processed task episode directories."""

from __future__ import annotations

import argparse
import json
import os
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


CAMERAS = ["head_left", "head_right", "wrist_left", "wrist_right"]


@dataclass(frozen=True)
class EpisodeRecord:
    task_id: str
    task_name: str
    description: str
    date: str
    episode_id: str
    duration_seconds: float | int | None
    episode_dir: Path


def build_manifest(
    processed_dir: str,
    visualizer_dir: str,
) -> dict[str, Any]:
    """Regenerate visualizer/manifest.json and per-task/date manifests."""

    processed_root = Path(processed_dir)
    visualizer_root = Path(visualizer_dir)

    records = scan_episode_records(processed_root)
    write_task_manifests(records, visualizer_root)
    top_manifest = build_top_manifest(records)
    write_json(visualizer_root / "manifest.json", top_manifest)
    print(f"Wrote {visualizer_root / 'manifest.json'}")
    return top_manifest


def scan_episode_records(processed_root: Path) -> list[EpisodeRecord]:
    tasks_root = processed_root / "tasks"
    if not tasks_root.exists():
        return []

    by_episode_id: dict[str, EpisodeRecord] = {}
    for meta_path in sorted(tasks_root.glob("*/*/*/meta.json")):
        episode_dir = meta_path.parent
        meta = read_json(meta_path)
        task_id = str(meta.get("task_id") or meta_path.parents[2].name)
        date = str(meta.get("date") or meta_path.parents[1].name)
        episode_id = str(meta.get("episode_id") or episode_dir.name)
        record = EpisodeRecord(
            task_id=task_id,
            task_name=str(meta.get("task_name") or task_id),
            description=str(meta.get("description") or ""),
            date=date,
            episode_id=episode_id,
            duration_seconds=meta.get("duration_seconds"),
            episode_dir=episode_dir,
        )
        existing = by_episode_id.get(episode_id)
        if existing is None or meta_path.stat().st_mtime >= (existing.episode_dir / "meta.json").stat().st_mtime:
            by_episode_id[episode_id] = record
    records = list(by_episode_id.values())
    return sorted(records, key=lambda item: (item.task_id, item.date, item.episode_id))


def write_task_manifests(
    records: list[EpisodeRecord],
    visualizer_root: Path,
) -> None:
    task_manifest_root = visualizer_root / "task_manifests"
    task_manifest_root.mkdir(parents=True, exist_ok=True)
    remove_stale_task_manifests(task_manifest_root)

    grouped: dict[tuple[str, str], list[EpisodeRecord]] = defaultdict(list)
    for record in records:
        grouped[(record.task_id, record.date)].append(record)

    for (task_id, date), episode_records in sorted(grouped.items()):
        manifest_path = task_manifest_root / task_id / f"{date}.json"
        manifest_path.parent.mkdir(parents=True, exist_ok=True)
        episode_records = sorted(episode_records, key=lambda item: item.episode_id)
        payload = {
            "task_id": task_id,
            "date": date,
            "episodes": [
                build_episode_manifest_item(record, manifest_path)
                for record in episode_records
            ],
        }
        write_json(manifest_path, payload)
        print(f"Wrote {manifest_path}")


def build_episode_manifest_item(
    record: EpisodeRecord,
    manifest_path: Path,
) -> dict[str, Any]:
    episode_dir = record.episode_dir
    expected_paths = {
        "thumb": episode_dir / "thumb.mp4",
        "action": episode_dir / "action.json",
        **{
            f"video:{camera_name}": episode_dir / "videos" / f"{camera_name}.mp4"
            for camera_name in CAMERAS
        },
    }
    warn_missing_files(record, expected_paths)

    return {
        "episode_id": record.episode_id,
        "duration_seconds": record.duration_seconds,
        "thumb": relpath(expected_paths["thumb"], manifest_path.parent),
        "videos": {
            camera_name: relpath(
                expected_paths[f"video:{camera_name}"],
                manifest_path.parent,
            )
            for camera_name in CAMERAS
        },
        "action": relpath(expected_paths["action"], manifest_path.parent),
    }


def warn_missing_files(record: EpisodeRecord, expected_paths: dict[str, Path]) -> None:
    missing = [label for label, path in expected_paths.items() if not path.exists()]
    if missing:
        print(
            "WARNING: "
            f"{record.episode_id} missing processed artifacts: {', '.join(missing)}"
        )


def build_top_manifest(
    records: list[EpisodeRecord],
) -> dict[str, Any]:
    grouped: dict[str, dict[str, Any]] = {}
    date_counts: dict[tuple[str, str], int] = defaultdict(int)

    for record in records:
        grouped.setdefault(
            record.task_id,
            {
                "task_id": record.task_id,
                "task_name": record.task_name,
                "description": record.description,
            },
        )
        date_counts[(record.task_id, record.date)] += 1

    tasks = []
    for task_id in sorted(grouped):
        task = grouped[task_id]
        dates = [
            {"date": date, "episode_count": count}
            for (date_task_id, date), count in sorted(date_counts.items())
            if date_task_id == task_id
        ]
        tasks.append(
            {
                "task_id": task["task_id"],
                "task_name": task["task_name"],
                "description": task["description"],
                "dates": dates,
            }
        )
    return {"tasks": tasks}


def remove_stale_task_manifests(task_manifest_root: Path) -> None:
    for json_path in task_manifest_root.glob("*/*.json"):
        json_path.unlink()


def relpath(target: Path, start_dir: Path) -> str:
    return Path(os.path.relpath(target, start=start_dir)).as_posix()


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.write_text(content, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build frontend manifest files from processed/tasks."
    )
    parser.add_argument(
        "--processed",
        default="processed",
        help="Processed output root containing tasks/<task>/<date>/<episode>.",
    )
    parser.add_argument(
        "--visualizer",
        default="visualizer",
        help="Visualizer root where manifest files are written.",
    )
    args = parser.parse_args()

    manifest = build_manifest(args.processed, args.visualizer)
    print("Top manifest:")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
