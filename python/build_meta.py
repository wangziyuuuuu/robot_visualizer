"""Build standardized episode meta.json files from raw episode metadata."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any


CAMERAS = ["head_left", "head_right", "wrist_left", "wrist_right"]


@dataclass(frozen=True)
class TaskInfo:
    task_id: str
    task_name: str
    description: str


@dataclass(frozen=True)
class EpisodePlan:
    raw_json_path: Path
    output_path: Path
    episode_id: str
    task_id: str
    date: str


def build_episode_meta(
    raw_json_path: str,
    output_path: str,
) -> dict[str, Any]:
    """Build one standardized meta.json file.

    The function is idempotent: if the target file already has identical
    content it is left untouched.
    """

    raw_path = Path(raw_json_path)
    raw_meta = read_json(raw_path)
    episode_id = episode_id_from_raw(raw_path, raw_meta)
    created_time = normalize_created_time(get_nested(raw_meta, "bag_info", "created_time", default=""))
    date = extract_date(created_time)
    task = task_info_from_raw(raw_meta)

    meta = {
        "episode_id": episode_id,
        "task_id": task.task_id,
        "task_name": task.task_name,
        "date": date,
        "description": task.description,
        "duration_seconds": get_nested(
            raw_meta,
            "bag_info",
            "bag_length_seconds",
            default=None,
        ),
        "fps": read_episode_fps(Path(output_path).parent),
        "robot_id": robot_id_from_episode_id(episode_id),
        "operator": get_nested(
            raw_meta,
            "operation_info",
            "operator_name",
            default="",
        ),
        "location": get_nested(
            raw_meta,
            "operation_info",
            "location",
            default="",
        ),
        "created_time": created_time,
        "cameras": CAMERAS,
    }

    write_json_idempotent(Path(output_path), meta)
    return meta


def scan_and_build_all(
    raw_data_dir: str,
    processed_dir: str,
) -> dict[str, Any]:
    """Scan raw_data_dir and build all processed/tasks/.../meta.json files."""

    raw_root = Path(raw_data_dir)
    processed_root = Path(processed_dir)

    plans: list[EpisodePlan] = []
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
        output_path = (
            processed_root
            / "tasks"
            / task.task_id
            / date
            / episode_id
            / "meta.json"
        )
        plans.append(
            EpisodePlan(
                raw_json_path=raw_json_path,
                output_path=output_path,
                episode_id=episode_id,
                task_id=task.task_id,
                date=date,
            )
        )

    for index, plan in enumerate(plans, start=1):
        print(
            f"[{index}/{len(plans)}] {plan.episode_id} -> "
            f"{plan.task_id}/{plan.date}"
        )
        build_episode_meta(str(plan.raw_json_path), str(plan.output_path))

    summary = {
        "total": len(plans),
        "task_count": len({plan.task_id for plan in plans}),
    }
    print_summary(summary)
    return summary


def task_info_from_raw(raw_meta: dict[str, Any]) -> TaskInfo:
    task_name = str(get_nested(raw_meta, "task_info", "task_name", default="") or "").strip()
    if not task_name:
        task_name = "unknown_task"
    task_id = stable_task_id(task_name)
    description = str(
        get_nested(raw_meta, "task_info", "description", default="")
        or get_nested(raw_meta, "project_info", "project_name", default="")
        or ""
    )
    return TaskInfo(
        task_id=task_id,
        task_name=task_name,
        description=description,
    )


def stable_task_id(task_name: str) -> str:
    normalized = task_name.strip().lower()
    normalized = re.sub(r"\s+", "_", normalized)
    normalized = re.sub(r"[^\w\u4e00-\u9fff-]+", "_", normalized, flags=re.UNICODE)
    normalized = re.sub(r"_+", "_", normalized).strip("_")
    return normalized or "unknown_task"


def read_episode_fps(episode_output_dir: Path) -> float | None:
    existing_meta = episode_output_dir / "meta.json"
    if existing_meta.exists():
        try:
            existing_fps = read_json(existing_meta).get("fps")
            if isinstance(existing_fps, (int, float)) and existing_fps > 0:
                return float(existing_fps)
        except Exception:
            pass

    videos_dir = episode_output_dir / "videos"
    fps_values: list[float] = []
    for camera_name in CAMERAS:
        video_path = videos_dir / f"{camera_name}.mp4"
        fps = read_video_fps(video_path)
        if fps is not None and fps > 0:
            fps_values.append(fps)
    return float(median(fps_values)) if fps_values else None


def read_video_fps(video_path: Path) -> float | None:
    if not video_path.exists():
        return None
    try:
        import cv2
    except ImportError:
        return None

    capture = cv2.VideoCapture(str(video_path))
    try:
        fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    finally:
        capture.release()
    return fps if fps > 0 else None


def episode_id_from_raw(raw_json_path: Path, raw_meta: dict[str, Any]) -> str:
    bag_name = str(get_nested(raw_meta, "bag_info", "bag_name", default=""))
    if bag_name:
        return Path(bag_name).stem
    return raw_json_path.stem


def robot_id_from_episode_id(episode_id: str) -> str:
    return episode_id.split("_", 1)[0] if episode_id else ""


def normalize_created_time(value: Any) -> str:
    text = str(value or "")
    if len(text) >= 19 and text[10] == "-" and text[13] == ":":
        return f"{text[:10]}T{text[11:]}"
    return text


def extract_date(created_time: str) -> str:
    return created_time[:10] if len(created_time) >= 10 else ""


def get_nested(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return default
        current = current[key]
    return current


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def write_json_idempotent(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        print(f"  {path} 已存在且内容一致，跳过")
        return
    path.write_text(content, encoding="utf-8")
    print(f"  Wrote {path}")


def print_summary(summary: dict[str, Any]) -> None:
    print("Summary:")
    print(f"  total episodes: {summary['total']}")
    print(f"  tasks: {summary['task_count']}")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build processed meta.json files from raw episode JSON files."
    )
    parser.add_argument(
        "--raw-data",
        default="raw_data",
        help="Directory containing raw <episode_id>.json files.",
    )
    parser.add_argument(
        "--processed",
        default="processed",
        help="Processed output root directory.",
    )
    parser.add_argument(
        "--one",
        default=None,
        help="Optional single raw JSON path to process.",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="Output meta.json path for --one.",
    )
    args = parser.parse_args()

    if args.one:
        if not args.output:
            raw_meta = read_json(Path(args.one))
            episode_id = episode_id_from_raw(Path(args.one), raw_meta)
            created_time = normalize_created_time(
                get_nested(raw_meta, "bag_info", "created_time", default="")
            )
            date = extract_date(created_time)
            task = task_info_from_raw(raw_meta)
            output = (
                Path(args.processed)
                / "tasks"
                / task.task_id
                / date
                / episode_id
                / "meta.json"
            )
        else:
            output = Path(args.output)
        build_episode_meta(args.one, str(output))
        return 0

    scan_and_build_all(args.raw_data, args.processed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
