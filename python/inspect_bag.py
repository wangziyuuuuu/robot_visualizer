"""Inspect an ROS2 MCAP rosbag used by the robot visualizer project."""

from __future__ import annotations

import argparse
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mcap_reader import (
    CAMERA_INFO_TOPICS,
    POSE_TOPICS,
    read_camera_info,
    read_first_pose_frame_ids,
    read_tf_static,
    read_topic_stats,
)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Inspect topics, /tf_static, camera intrinsics, and TF connectivity."
    )
    parser.add_argument("bag_path", type=Path, help="Path to a ROS2 .mcap file or bag dir.")
    args = parser.parse_args()

    bag_path = args.bag_path
    print(f"Bag: {bag_path}")
    print()

    topic_stats = read_topic_stats(bag_path)
    print_topic_stats(topic_stats)

    tf_transforms = read_tf_static(bag_path)
    print_tf_static(tf_transforms)

    camera_infos = {
        camera_name: read_camera_info(bag_path, topic)
        for camera_name, topic in CAMERA_INFO_TOPICS.items()
    }
    print_camera_infos(camera_infos)

    pose_frames = read_first_pose_frame_ids(bag_path)
    print_pose_frames(pose_frames)

    print_tf_connectivity(tf_transforms, camera_infos, pose_frames)
    return 0


def print_topic_stats(topic_stats: list[dict[str, Any]]) -> None:
    print("Topics:")
    if not topic_stats:
        print("  (no topics found)")
        print()
        return

    for stat in topic_stats:
        custom_note = " [custom skipped]" if stat["is_custom_type"] else ""
        start_time = format_time_ns(stat["start_time_ns"])
        end_time = format_time_ns(stat["end_time_ns"])
        print(
            f"  {stat['topic']}\n"
            f"    type: {stat['msgtype']}{custom_note}\n"
            f"    count: {stat['message_count']}\n"
            f"    start: {start_time}\n"
            f"    end:   {end_time}"
        )
    print()


def print_tf_static(transforms: list[dict[str, Any]]) -> None:
    print("/tf_static transforms:")
    if not transforms:
        print("  (no /tf_static transforms found)")
        print()
        return

    for transform in sorted(
        transforms, key=lambda item: (item["frame_id"], item["child_frame_id"])
    ):
        translation = transform["translation"]
        rotation = transform["rotation"]
        print(
            f"  {transform['frame_id']} -> {transform['child_frame_id']}"
            f" | xyz=({translation['x']:.6g}, {translation['y']:.6g}, {translation['z']:.6g})"
            f" | quat=({rotation['x']:.6g}, {rotation['y']:.6g}, "
            f"{rotation['z']:.6g}, {rotation['w']:.6g})"
        )
    print()

    print("/tf_static tree:")
    print_tree(transforms)
    print()


def print_tree(transforms: list[dict[str, Any]]) -> None:
    children_by_parent: dict[str, list[str]] = defaultdict(list)
    all_parents: set[str] = set()
    all_children: set[str] = set()
    for transform in transforms:
        parent = transform["frame_id"]
        child = transform["child_frame_id"]
        if not parent or not child:
            continue
        children_by_parent[parent].append(child)
        all_parents.add(parent)
        all_children.add(child)

    roots = sorted(all_parents - all_children)
    if not roots:
        roots = sorted(all_parents)[:1]
    if not roots:
        print("  (no valid frame edges)")
        return

    visited: set[str] = set()
    for root in roots:
        print_tree_node(root, children_by_parent, visited, depth=1)

    remaining = sorted((all_parents | all_children) - visited)
    for frame in remaining:
        print(f"  {frame} (disconnected or cyclic component)")


def print_tree_node(
    frame: str,
    children_by_parent: dict[str, list[str]],
    visited: set[str],
    depth: int,
) -> None:
    indent = "  " * depth
    cycle_note = " (cycle)" if frame in visited else ""
    print(f"{indent}{frame}{cycle_note}")
    if frame in visited:
        return
    visited.add(frame)
    for child in sorted(children_by_parent.get(frame, [])):
        print_tree_node(child, children_by_parent, visited, depth + 1)


def print_camera_infos(camera_infos: dict[str, dict[str, Any]]) -> None:
    print("CameraInfo summaries:")
    for camera_name, info in camera_infos.items():
        topic = CAMERA_INFO_TOPICS[camera_name]
        if not info:
            print(f"  {camera_name}: missing ({topic})")
            continue

        k = info.get("K", [])
        fx = k[0] if len(k) > 0 else None
        fy = k[4] if len(k) > 4 else None
        cx = k[2] if len(k) > 2 else None
        cy = k[5] if len(k) > 5 else None
        print(
            f"  {camera_name}: {info.get('width')}x{info.get('height')}"
            f", frame_id={info.get('frame_id') or '(empty)'}"
            f", distortion={info.get('distortion_model') or '(empty)'}"
            f", fx={format_number(fx)}, fy={format_number(fy)}, "
            f"cx={format_number(cx)}, cy={format_number(cy)}"
        )
    print()


def print_pose_frames(pose_frames: dict[str, dict[str, Any]]) -> None:
    print("PoseStamped source frames:")
    for arm_name, topic in POSE_TOPICS.items():
        pose_frame = pose_frames.get(arm_name)
        if not pose_frame:
            print(f"  {arm_name}: missing ({topic})")
            continue
        print(
            f"  {arm_name}: frame_id={pose_frame.get('frame_id') or '(empty)'}"
            f" ({topic})"
        )
    print()


def print_tf_connectivity(
    transforms: list[dict[str, Any]],
    camera_infos: dict[str, dict[str, Any]],
    pose_frames: dict[str, dict[str, Any]],
) -> None:
    print("TF chain probe: PoseStamped frame -> camera optical frame")
    graph = build_undirected_graph(transforms)
    if not graph:
        print("  INCOMPLETE: /tf_static is empty, so no transform chain can be verified.")
        print()
        return

    any_probe = False
    for arm_name, pose_frame_info in pose_frames.items():
        source_frame = pose_frame_info.get("frame_id", "")
        for camera_name, camera_info in camera_infos.items():
            target_frame = camera_info.get("frame_id", "")
            any_probe = True
            result = probe_path(graph, source_frame, target_frame)
            prefix = f"  {arm_name} -> {camera_name}: "
            if result["status"] == "complete":
                print(prefix + "COMPLETE")
                print("    path: " + " -> ".join(result["path"]))
            else:
                print(prefix + "INCOMPLETE")
                print(f"    source frame: {source_frame or '(missing)'}")
                print(f"    target frame: {target_frame or '(missing)'}")
                print("    missing link: " + result["reason"])

    if not any_probe:
        print(
            "  INCOMPLETE: pose topics or camera_info topics are missing, "
            "so the chain endpoints cannot be identified."
        )
    print()


def build_undirected_graph(
    transforms: list[dict[str, Any]],
) -> dict[str, set[str]]:
    graph: dict[str, set[str]] = defaultdict(set)
    for transform in transforms:
        parent = transform["frame_id"]
        child = transform["child_frame_id"]
        if not parent or not child:
            continue
        graph[parent].add(child)
        graph[child].add(parent)
    return graph


def probe_path(
    graph: dict[str, set[str]],
    source_frame: str,
    target_frame: str,
) -> dict[str, Any]:
    if not source_frame:
        return {
            "status": "incomplete",
            "reason": "PoseStamped header.frame_id is empty or the pose topic has no messages.",
        }
    if not target_frame:
        return {
            "status": "incomplete",
            "reason": "CameraInfo header.frame_id is empty or the camera_info topic has no messages.",
        }
    if source_frame not in graph:
        return {
            "status": "incomplete",
            "reason": f"source frame {source_frame!r} is absent from /tf_static.",
        }
    if target_frame not in graph:
        return {
            "status": "incomplete",
            "reason": (
                f"camera optical frame {target_frame!r} is absent from /tf_static; "
                "this usually means the camera extrinsic / hand-eye calibration "
                "transform is missing."
            ),
        }

    path = shortest_path(graph, source_frame, target_frame)
    if path:
        return {"status": "complete", "path": path}

    source_component = connected_component(graph, source_frame)
    target_component = connected_component(graph, target_frame)
    source_hint = summarize_component(source_component)
    target_hint = summarize_component(target_component)
    return {
        "status": "incomplete",
        "reason": (
            f"no static transform connects the source component ({source_hint}) "
            f"to the camera component ({target_hint}); the missing segment is "
            "the static extrinsic/hand-eye link between these components."
        ),
    }


def shortest_path(
    graph: dict[str, set[str]],
    source_frame: str,
    target_frame: str,
) -> list[str]:
    queue: deque[tuple[str, list[str]]] = deque([(source_frame, [source_frame])])
    visited = {source_frame}
    while queue:
        frame, path = queue.popleft()
        if frame == target_frame:
            return path
        for next_frame in sorted(graph.get(frame, [])):
            if next_frame in visited:
                continue
            visited.add(next_frame)
            queue.append((next_frame, path + [next_frame]))
    return []


def connected_component(graph: dict[str, set[str]], start_frame: str) -> set[str]:
    queue = deque([start_frame])
    visited = {start_frame}
    while queue:
        frame = queue.popleft()
        for next_frame in graph.get(frame, []):
            if next_frame in visited:
                continue
            visited.add(next_frame)
            queue.append(next_frame)
    return visited


def summarize_component(component: set[str], limit: int = 5) -> str:
    frames = sorted(component)
    shown = ", ".join(frames[:limit])
    if len(frames) > limit:
        shown += f", ... ({len(frames)} frames)"
    return shown


def format_time_ns(timestamp_ns: int | None) -> str:
    if timestamp_ns is None:
        return "(none)"
    seconds = timestamp_ns / 1_000_000_000
    if seconds > 946684800:
        iso = datetime.fromtimestamp(seconds, tz=timezone.utc).isoformat()
        return f"{timestamp_ns} ({iso})"
    return str(timestamp_ns)


def format_number(value: float | None) -> str:
    if value is None:
        return "n/a"
    return f"{value:.6g}"


if __name__ == "__main__":
    raise SystemExit(main())
