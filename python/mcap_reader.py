"""Reusable helpers for reading ROS2 MCAP rosbag files.

This module intentionally supports only standard ROS2 message types for the
first version. Custom robot feedback messages such as ``hdas_msg/*`` and
``system_manager_msg/*`` are skipped.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any


CUSTOM_MSGTYPE_PREFIXES = ("hdas_msg/", "system_manager_msg/")

IMAGE_TOPICS = {
    "head_left": "/hdas/camera_head/left_raw/image_raw_color/compressed",
    "head_right": "/hdas/camera_head/right_raw/image_raw_color/compressed",
    "wrist_left": "/hdas/camera_wrist_left/color/image_raw/compressed",
    "wrist_right": "/hdas/camera_wrist_right/color/image_raw/compressed",
}

CAMERA_INFO_TOPICS = {
    "head_left": "/calib/head_left/camera_info",
    "head_right": "/calib/head_right/camera_info",
    "wrist_left": "/calib/arm_left/camera_info",
    "wrist_right": "/calib/arm_right/camera_info",
}

POSE_TOPICS = {
    "arm_left": "/motion_control/pose_ee_arm_left",
    "arm_right": "/motion_control/pose_ee_arm_right",
}

TF_STATIC_TOPIC = "/tf_static"


class McapReaderError(RuntimeError):
    """Raised when a standard message cannot be read from an MCAP file."""


def is_custom_msgtype(msgtype: str) -> bool:
    """Return True for custom message types that this project skips."""

    return msgtype.startswith(CUSTOM_MSGTYPE_PREFIXES)


def iter_messages(
    bag_path: str | Path,
    topics: list[str],
) -> Iterator[tuple[str, int, Any]]:
    """Yield ``(topic, timestamp_ns, msg)`` for requested topics in time order.

    Missing topics are skipped silently. Connections with custom message types
    are also skipped so batch processing does not fail on currently unused robot
    status topics.
    """

    if not topics:
        return

    topic_set = set(topics)
    with open_reader(bag_path) as reader:
        connections = [
            connection
            for connection in reader.connections
            if connection.topic in topic_set and not is_custom_msgtype(connection.msgtype)
        ]
        if not connections:
            return

        for connection, timestamp_ns, rawdata in reader.messages(connections=connections):
            try:
                msg = reader.deserialize(rawdata, connection.msgtype)
            except Exception as exc:  # pragma: no cover - depends on bag content.
                raise McapReaderError(
                    f"Failed to deserialize standard topic {connection.topic!r} "
                    f"with type {connection.msgtype!r} in {bag_path}."
                ) from exc
            yield connection.topic, int(timestamp_ns), msg


def decode_compressed_image(msg: Any):
    """Decode ``sensor_msgs/msg/CompressedImage`` into a numpy BGR image."""

    try:
        import cv2
        import numpy as np
    except ImportError as exc:  # pragma: no cover - environment dependent.
        raise ImportError(
            "decode_compressed_image requires numpy and opencv-python. "
            "Install with: pip install numpy opencv-python"
        ) from exc

    encoded = bytes(msg.data)
    image = cv2.imdecode(np.frombuffer(encoded, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Failed to decode CompressedImage payload as an image.")
    return image


def read_camera_info(bag_path: str | Path, topic: str) -> dict[str, Any]:
    """Read the first CameraInfo message from a topic.

    Returns an empty dict when the topic is absent or contains no messages.
    """

    for _, timestamp_ns, msg in iter_messages(bag_path, [topic]):
        header = getattr(msg, "header", None)
        roi = getattr(msg, "roi", None)
        return {
            "topic": topic,
            "timestamp_ns": timestamp_ns,
            "frame_id": getattr(header, "frame_id", "") if header else "",
            "width": int(getattr(msg, "width", 0)),
            "height": int(getattr(msg, "height", 0)),
            "distortion_model": str(getattr(msg, "distortion_model", "")),
            "K": _float_list(getattr(msg, "k", [])),
            "D": _float_list(getattr(msg, "d", [])),
            "R": _float_list(getattr(msg, "r", [])),
            "P": _float_list(getattr(msg, "p", [])),
            "binning_x": int(getattr(msg, "binning_x", 0)),
            "binning_y": int(getattr(msg, "binning_y", 0)),
            "roi": {
                "x_offset": int(getattr(roi, "x_offset", 0)) if roi else 0,
                "y_offset": int(getattr(roi, "y_offset", 0)) if roi else 0,
                "height": int(getattr(roi, "height", 0)) if roi else 0,
                "width": int(getattr(roi, "width", 0)) if roi else 0,
                "do_rectify": bool(getattr(roi, "do_rectify", False)) if roi else False,
            },
        }
    return {}


def read_tf_static(bag_path: str | Path) -> list[dict[str, Any]]:
    """Return all transforms published on ``/tf_static``."""

    transforms: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for _, bag_timestamp_ns, msg in iter_messages(bag_path, [TF_STATIC_TOPIC]):
        for transform_stamped in getattr(msg, "transforms", []):
            header = getattr(transform_stamped, "header", None)
            transform = getattr(transform_stamped, "transform", None)
            translation = getattr(transform, "translation", None)
            rotation = getattr(transform, "rotation", None)
            frame_id = getattr(header, "frame_id", "") if header else ""
            child_frame_id = getattr(transform_stamped, "child_frame_id", "")
            key = (
                frame_id,
                child_frame_id,
                float(getattr(translation, "x", 0.0)),
                float(getattr(translation, "y", 0.0)),
                float(getattr(translation, "z", 0.0)),
                float(getattr(rotation, "x", 0.0)),
                float(getattr(rotation, "y", 0.0)),
                float(getattr(rotation, "z", 0.0)),
                float(getattr(rotation, "w", 1.0)),
            )
            if key in seen:
                continue
            seen.add(key)
            transforms.append(
                {
                    "bag_timestamp_ns": bag_timestamp_ns,
                    "stamp_ns": _stamp_to_ns(getattr(header, "stamp", None)),
                    "frame_id": frame_id,
                    "child_frame_id": child_frame_id,
                    "translation": {
                        "x": float(getattr(translation, "x", 0.0)),
                        "y": float(getattr(translation, "y", 0.0)),
                        "z": float(getattr(translation, "z", 0.0)),
                    },
                    "rotation": {
                        "x": float(getattr(rotation, "x", 0.0)),
                        "y": float(getattr(rotation, "y", 0.0)),
                        "z": float(getattr(rotation, "z", 0.0)),
                        "w": float(getattr(rotation, "w", 1.0)),
                    },
                }
            )
    return transforms


def read_first_pose_frame_ids(bag_path: str | Path) -> dict[str, dict[str, Any]]:
    """Read the first PoseStamped header frame for each configured arm topic."""

    result: dict[str, dict[str, Any]] = {}
    for arm_name, topic in POSE_TOPICS.items():
        for _, timestamp_ns, msg in iter_messages(bag_path, [topic]):
            header = getattr(msg, "header", None)
            result[arm_name] = {
                "topic": topic,
                "timestamp_ns": timestamp_ns,
                "frame_id": getattr(header, "frame_id", "") if header else "",
            }
            break
    return result


def read_topic_stats(bag_path: str | Path) -> list[dict[str, Any]]:
    """Return topic type, message count, and first/last bag timestamps."""

    stats_by_topic: dict[str, dict[str, Any]] = {}
    with open_reader(bag_path) as reader:
        for connection in reader.connections:
            stats_by_topic.setdefault(
                connection.topic,
                {
                    "topic": connection.topic,
                    "msgtype": connection.msgtype,
                    "message_count": 0,
                    "start_time_ns": None,
                    "end_time_ns": None,
                    "is_custom_type": is_custom_msgtype(connection.msgtype),
                },
            )

        for connection, timestamp_ns, _rawdata in reader.messages():
            stat = stats_by_topic.setdefault(
                connection.topic,
                {
                    "topic": connection.topic,
                    "msgtype": connection.msgtype,
                    "message_count": 0,
                    "start_time_ns": None,
                    "end_time_ns": None,
                    "is_custom_type": is_custom_msgtype(connection.msgtype),
                },
            )
            timestamp_ns = int(timestamp_ns)
            stat["message_count"] += 1
            stat["start_time_ns"] = (
                timestamp_ns
                if stat["start_time_ns"] is None
                else min(stat["start_time_ns"], timestamp_ns)
            )
            stat["end_time_ns"] = (
                timestamp_ns
                if stat["end_time_ns"] is None
                else max(stat["end_time_ns"], timestamp_ns)
            )

    return sorted(stats_by_topic.values(), key=lambda item: item["topic"])


def open_reader(bag_path: str | Path):
    """Open an MCAP/rosbag path with rosbags' high-level reader."""

    path = Path(bag_path)
    if not path.exists():
        raise FileNotFoundError(f"Bag path does not exist: {path}")

    try:
        from rosbags.highlevel import AnyReader
    except ImportError as exc:  # pragma: no cover - environment dependent.
        raise ImportError(
            "mcap_reader requires rosbags. Install with: pip install rosbags"
        ) from exc

    paths = [path]
    typestore = _default_typestore()
    if typestore is not None:
        try:
            return AnyReader(paths, default_typestore=typestore)
        except TypeError:
            pass
    return AnyReader(paths)


def _default_typestore():
    try:
        from rosbags.typesys import Stores, get_typestore
    except Exception:
        return None

    preferred_store_names = (
        "ROS2_HUMBLE",
        "ROS2_IRON",
        "ROS2_JAZZY",
        "ROS2_FOXY",
        "LATEST",
    )
    for store_name in preferred_store_names:
        store = getattr(Stores, store_name, None)
        if store is None:
            continue
        try:
            return get_typestore(store)
        except Exception:
            continue
    return None


def _float_list(values: Iterable[Any]) -> list[float]:
    return [float(value) for value in values]


def _stamp_to_ns(stamp: Any) -> int | None:
    if stamp is None:
        return None
    sec = int(getattr(stamp, "sec", 0))
    nanosec = int(getattr(stamp, "nanosec", 0))
    return sec * 1_000_000_000 + nanosec
