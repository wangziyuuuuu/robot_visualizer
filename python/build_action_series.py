"""Build per-frame robot action time series for one episode.

The action representation is 14D: left arm 7D followed by right arm 7D.
Each arm contributes end-effector position xyz in base_link, end-effector
orientation as roll/pitch/yaw, and one gripper opening scalar.

Euler angles use scipy's lowercase "xyz" sequence, which is extrinsic xyz, in
radians. No camera transforms, CameraInfo, TF static extrinsics, or projection
math are used here.
"""

from __future__ import annotations

import argparse
import json
from bisect import bisect_left
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

from scipy.spatial.transform import Rotation

from mcap_reader import IMAGE_TOPICS, POSE_TOPICS, iter_messages


EULER_SEQUENCE = "xyz"
EULER_CONVENTION = "xyz_extrinsic_radians"
GRIPPER_SOURCES = {
    "left": {
        "topic": "/motion_target/target_position_gripper_left",
        "field": "position[0]",
    },
    "right": {
        "topic": "/motion_target/target_position_gripper_right",
        "field": "position[0]",
    },
}
GRIPPER_SOURCE_DESCRIPTION = (
    "left /motion_target/target_position_gripper_left JointState.position[0]; "
    "right /motion_target/target_position_gripper_right JointState.position[0]; "
    "binarized gripper command, values >=50 map to 1, values <50 map to 0; "
    "values already in [0, 1] use threshold 0.5"
)
ARM_CONFIG = {
    "left": {
        "pose_topic": POSE_TOPICS["arm_left"],
        "gripper_topic": GRIPPER_SOURCES["left"]["topic"],
    },
    "right": {
        "pose_topic": POSE_TOPICS["arm_right"],
        "gripper_topic": GRIPPER_SOURCES["right"]["topic"],
    },
}


@dataclass(frozen=True)
class PoseSample:
    timestamp_ns: int
    position: tuple[float, float, float]
    rotation_rpy: tuple[float, float, float]


@dataclass(frozen=True)
class ScalarSample:
    timestamp_ns: int
    value: float


@dataclass(frozen=True)
class TopicTiming:
    topic: str
    count: int
    first_timestamp_ns: int | None
    last_timestamp_ns: int | None
    fps: float


def build_episode_action(
    mcap_path: str,
    output_dir: str,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Build output_dir/action.json idempotently."""

    output_path = Path(output_dir) / "action.json"
    if output_path.exists() and not overwrite:
        existing = read_json(output_path)
        if existing.get("gripper_source") == GRIPPER_SOURCE_DESCRIPTION:
            print(f"{output_path} already exists, skipping")
            return existing
        print(f"{output_path} uses stale gripper source, regenerating")

    action = compute_episode_action(Path(mcap_path))
    write_json(output_path, action)
    print(f"Wrote {output_path}")
    return action


def compute_episode_action(bag_path: Path) -> dict[str, Any]:
    timing = choose_video_timing(bag_path)
    sample_timestamps = build_sample_timestamps(timing)
    sample_times = build_sample_times(timing)

    arms: dict[str, dict[str, Any]] = {}
    for arm_name, config in ARM_CONFIG.items():
        pose_samples = read_pose_samples(bag_path, config["pose_topic"])
        gripper_samples = read_gripper_samples(bag_path, config["gripper_topic"])
        arms[arm_name] = align_arm_samples(
            sample_times=sample_times,
            sample_timestamps=sample_timestamps,
            pose_samples=pose_samples,
            gripper_samples=gripper_samples,
        )

    return {
        "fps": round(timing.fps, 6),
        "sample_source": timing.topic,
        "euler_convention": EULER_CONVENTION,
        "gripper_source": GRIPPER_SOURCE_DESCRIPTION,
        "arms": arms,
    }


def choose_video_timing(bag_path: Path) -> TopicTiming:
    timings = [scan_topic_timing(bag_path, topic) for topic in IMAGE_TOPICS.values()]
    head_left_timing = scan_topic_timing(bag_path, IMAGE_TOPICS["head_left"])
    if head_left_timing.count > 1 and head_left_timing.fps > 0:
        return head_left_timing

    valid = [timing for timing in timings if timing.count > 1 and timing.fps > 0]
    if valid:
        first = min(t.first_timestamp_ns for t in valid if t.first_timestamp_ns is not None)
        last = max(t.last_timestamp_ns for t in valid if t.last_timestamp_ns is not None)
        fps = median(t.fps for t in valid)
        duration = (last - first) / 1_000_000_000 if last > first else 0.0
        count = int(round(duration * fps)) + 1 if duration > 0 else max(t.count for t in valid)
        return TopicTiming("median_camera_fps", count, first, last, fps)

    pose_timings = [
        scan_topic_timing(bag_path, config["pose_topic"])
        for config in ARM_CONFIG.values()
    ]
    valid_pose = [timing for timing in pose_timings if timing.count > 1 and timing.fps > 0]
    if valid_pose:
        return max(valid_pose, key=lambda timing: timing.count)

    raise RuntimeError("No usable image or pose timestamps found for action sampling.")


def build_sample_timestamps(timing: TopicTiming) -> list[int]:
    if timing.count <= 0 or timing.first_timestamp_ns is None or timing.fps <= 0:
        return []
    return [
        timing.first_timestamp_ns + round(index / timing.fps * 1_000_000_000)
        for index in range(timing.count)
    ]


def build_sample_times(timing: TopicTiming) -> list[float]:
    if timing.count <= 0 or timing.fps <= 0:
        return []
    return [round(index / timing.fps, 6) for index in range(timing.count)]


def align_arm_samples(
    sample_times: list[float],
    sample_timestamps: list[int],
    pose_samples: list[PoseSample],
    gripper_samples: list[ScalarSample],
) -> dict[str, Any]:
    pose_timestamps = [sample.timestamp_ns for sample in pose_samples]
    gripper_timestamps = [sample.timestamp_ns for sample in gripper_samples]
    positions: list[list[float] | None] = []
    rotations: list[list[float] | None] = []
    grippers: list[float | None] = []

    for timestamp_ns in sample_timestamps:
        pose = nearest_sample(pose_samples, pose_timestamps, timestamp_ns)
        gripper = nearest_sample(gripper_samples, gripper_timestamps, timestamp_ns)
        positions.append(round_list(pose.position) if pose is not None else None)
        rotations.append(round_list(pose.rotation_rpy) if pose is not None else None)
        grippers.append(round(gripper.value, 6) if gripper is not None else None)

    return {
        "t": sample_times,
        "position": positions,
        "rotation_rpy": rotations,
        "gripper": grippers,
    }


def read_pose_samples(bag_path: Path, topic: str) -> list[PoseSample]:
    samples: list[PoseSample] = []
    for _, timestamp_ns, msg in iter_messages(bag_path, [topic]):
        pose = getattr(msg, "pose", None)
        if pose is None:
            continue
        position = getattr(pose, "position", None)
        orientation = getattr(pose, "orientation", None)
        quaternion_xyzw = [
            float(getattr(orientation, "x", 0.0)),
            float(getattr(orientation, "y", 0.0)),
            float(getattr(orientation, "z", 0.0)),
            float(getattr(orientation, "w", 1.0)),
        ]
        rotation_rpy = tuple(
            float(value)
            for value in Rotation.from_quat(quaternion_xyzw).as_euler(
                EULER_SEQUENCE,
                degrees=False,
            )
        )
        samples.append(
            PoseSample(
                timestamp_ns=timestamp_ns,
                position=(
                    float(getattr(position, "x", 0.0)),
                    float(getattr(position, "y", 0.0)),
                    float(getattr(position, "z", 0.0)),
                ),
                rotation_rpy=rotation_rpy,
            )
        )
    return samples


def read_gripper_samples(bag_path: Path, topic: str) -> list[ScalarSample]:
    samples: list[ScalarSample] = []
    for _, timestamp_ns, msg in iter_messages(bag_path, [topic]):
        positions = getattr(msg, "position", [])
        if len(positions) == 0:
            continue
        samples.append(
            ScalarSample(
                timestamp_ns=timestamp_ns,
                value=normalize_gripper_value(float(positions[0])),
            )
        )
    return samples


def normalize_gripper_value(value: float) -> float:
    if 0.0 <= value <= 1.0:
        return 1.0 if value >= 0.5 else 0.0
    return 1.0 if value >= 50.0 else 0.0


def scan_topic_timing(bag_path: Path, topic: str) -> TopicTiming:
    count = 0
    first_timestamp_ns: int | None = None
    last_timestamp_ns: int | None = None
    for _, timestamp_ns, _ in iter_messages(bag_path, [topic]):
        if first_timestamp_ns is None:
            first_timestamp_ns = timestamp_ns
        last_timestamp_ns = timestamp_ns
        count += 1

    fps = 0.0
    if count > 1 and first_timestamp_ns is not None and last_timestamp_ns is not None:
        duration_seconds = (last_timestamp_ns - first_timestamp_ns) / 1_000_000_000
        fps = (count - 1) / duration_seconds if duration_seconds > 0 else 0.0
    return TopicTiming(topic, count, first_timestamp_ns, last_timestamp_ns, fps)


def nearest_sample(
    samples: list[Any],
    sorted_timestamps: list[int],
    timestamp_ns: int,
) -> Any | None:
    if not samples:
        return None
    insert_at = bisect_left(sorted_timestamps, timestamp_ns)
    if insert_at <= 0:
        return samples[0]
    if insert_at >= len(samples):
        return samples[-1]
    before = insert_at - 1
    after = insert_at
    if timestamp_ns - sorted_timestamps[before] <= sorted_timestamps[after] - timestamp_ns:
        return samples[before]
    return samples[after]


def round_list(values: tuple[float, ...]) -> list[float]:
    return [round(value, 6) for value in values]


def read_json(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return data if isinstance(data, dict) else {}


def write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") == content:
        return
    path.write_text(content, encoding="utf-8")


def print_summary(action: dict[str, Any]) -> None:
    print(f"fps={action.get('fps')} sample_source={action.get('sample_source')}")
    for arm_name in ("left", "right"):
        arm = action.get("arms", {}).get(arm_name, {})
        print(
            f"{arm_name}: samples={len(arm.get('t', []))}, "
            f"positions={len(arm.get('position', []))}, "
            f"gripper={len(arm.get('gripper', []))}"
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Generate action.json for per-frame robot action charts."
    )
    parser.add_argument("--mcap", required=True, help="Path to one episode .mcap file.")
    parser.add_argument("--out", required=True, help="Episode output directory.")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate action.json when it already exists.",
    )
    args = parser.parse_args()

    action = build_episode_action(args.mcap, args.out, overwrite=args.overwrite)
    print_summary(action)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
