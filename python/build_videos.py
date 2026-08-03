"""Build browser-compatible MP4 videos from compressed image topics."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import imageio_ffmpeg

from mcap_reader import IMAGE_TOPICS, decode_compressed_image, iter_messages


VIDEO_TOPIC_TO_NAME = {
    IMAGE_TOPICS["head_left"]: "head_left",
    IMAGE_TOPICS["head_right"]: "head_right",
    IMAGE_TOPICS["wrist_left"]: "wrist_left",
    IMAGE_TOPICS["wrist_right"]: "wrist_right",
}

THUMB_SOURCE_TOPIC = IMAGE_TOPICS["head_left"]
THUMB_WIDTH = 320
THUMB_SECONDS = 8.0
THUMB_FPS = 10.0


@dataclass(frozen=True)
class TopicTiming:
    count: int
    first_timestamp_ns: int | None
    last_timestamp_ns: int | None
    fps: float
    duration_seconds: float


@dataclass(frozen=True)
class VideoResult:
    name: str
    path: str
    skipped: bool
    frame_count: int
    fps: float
    duration_seconds: float
    width: int | None
    height: int | None
    size_bytes: int


def build_episode_videos(
    mcap_path: str,
    output_dir: str,
    overwrite: bool = False,
) -> dict[str, VideoResult]:
    """Decode four camera topics to MP4 files plus a lightweight thumbnail."""

    bag_path = Path(mcap_path)
    out_dir = Path(output_dir)
    videos_dir = out_dir / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
    results: dict[str, VideoResult] = {}

    topics = list(VIDEO_TOPIC_TO_NAME.items())
    for index, (topic, name) in enumerate(topics, start=1):
        output_path = videos_dir / f"{name}.mp4"
        print(f"[camera {index}/{len(topics)}] {name}: {topic}")
        if output_path.exists() and not overwrite:
            print(f"  {output_path} 已存在，跳过")
            results[name] = inspect_video_file(name, output_path, skipped=True)
            continue

        timing = scan_topic_timing(bag_path, topic)
        print(
            f"  messages={timing.count}, duration={timing.duration_seconds:.3f}s, "
            f"fps={timing.fps:.3f}"
        )
        results[name] = write_topic_video(
            bag_path=bag_path,
            topic=topic,
            name=name,
            output_path=output_path,
            timing=timing,
            ffmpeg_path=ffmpeg_path,
            overwrite=overwrite,
        )

    thumb_path = out_dir / "thumb.mp4"
    print("[thumb] head_left preview")
    if thumb_path.exists() and not overwrite:
        print(f"  {thumb_path} 已存在，跳过")
        results["thumb"] = inspect_video_file("thumb", thumb_path, skipped=True)
    else:
        head_timing = scan_topic_timing(bag_path, THUMB_SOURCE_TOPIC)
        results["thumb"] = write_thumb_video(
            bag_path=bag_path,
            topic=THUMB_SOURCE_TOPIC,
            output_path=thumb_path,
            source_timing=head_timing,
            ffmpeg_path=ffmpeg_path,
            overwrite=overwrite,
        )

    return results


def scan_topic_timing(bag_path: Path, topic: str) -> TopicTiming:
    count = 0
    first_timestamp_ns: int | None = None
    last_timestamp_ns: int | None = None

    for _, timestamp_ns, _ in iter_messages(bag_path, [topic]):
        if first_timestamp_ns is None:
            first_timestamp_ns = timestamp_ns
        last_timestamp_ns = timestamp_ns
        count += 1

    if count <= 1 or first_timestamp_ns is None or last_timestamp_ns is None:
        return TopicTiming(
            count=count,
            first_timestamp_ns=first_timestamp_ns,
            last_timestamp_ns=last_timestamp_ns,
            fps=0.0,
            duration_seconds=0.0,
        )

    duration_seconds = (last_timestamp_ns - first_timestamp_ns) / 1_000_000_000
    fps = (count - 1) / duration_seconds if duration_seconds > 0 else 0.0
    return TopicTiming(
        count=count,
        first_timestamp_ns=first_timestamp_ns,
        last_timestamp_ns=last_timestamp_ns,
        fps=fps,
        duration_seconds=duration_seconds,
    )


def write_topic_video(
    bag_path: Path,
    topic: str,
    name: str,
    output_path: Path,
    timing: TopicTiming,
    ffmpeg_path: str,
    overwrite: bool,
) -> VideoResult:
    if timing.count == 0:
        raise RuntimeError(f"No messages found for topic: {topic}")

    process: subprocess.Popen[bytes] | None = None
    frame_count = 0
    width: int | None = None
    height: int | None = None
    fps = timing.fps or 1.0
    tmp_path = temp_mp4_path(output_path)
    if tmp_path.exists():
        tmp_path.unlink()

    try:
        for _, _, msg in iter_messages(bag_path, [topic]):
            frame = decode_compressed_image(msg)
            if height is None or width is None:
                height, width = frame.shape[:2]
                process = open_ffmpeg_writer(
                    ffmpeg_path=ffmpeg_path,
                    output_path=tmp_path,
                    width=width,
                    height=height,
                    fps=fps,
                    crf=22,
                    overwrite=True,
                )
            assert process is not None
            if frame.shape[1] != width or frame.shape[0] != height:
                frame = cv2.resize(frame, (width, height), interpolation=cv2.INTER_AREA)
            process.stdin.write(frame.tobytes())
            frame_count += 1
    finally:
        close_ffmpeg_writer(process)

    replace_output(tmp_path, output_path, overwrite=overwrite)
    return VideoResult(
        name=name,
        path=str(output_path),
        skipped=False,
        frame_count=frame_count,
        fps=fps,
        duration_seconds=frame_count / fps if fps > 0 else 0.0,
        width=width,
        height=height,
        size_bytes=output_path.stat().st_size,
    )


def write_thumb_video(
    bag_path: Path,
    topic: str,
    output_path: Path,
    source_timing: TopicTiming,
    ffmpeg_path: str,
    overwrite: bool,
) -> VideoResult:
    if source_timing.count == 0:
        raise RuntimeError(f"No messages found for thumbnail source topic: {topic}")

    source_fps = source_timing.fps or THUMB_FPS
    stride = max(1, round(source_fps / THUMB_FPS))
    max_source_frames = (
        source_timing.count
        if source_timing.duration_seconds <= 0
        else min(source_timing.count, math.ceil(THUMB_SECONDS * source_fps))
    )

    process: subprocess.Popen[bytes] | None = None
    frame_count = 0
    source_index = 0
    width: int | None = None
    height: int | None = None
    tmp_path = temp_mp4_path(output_path)
    if tmp_path.exists():
        tmp_path.unlink()

    try:
        for _, _, msg in iter_messages(bag_path, [topic]):
            if source_index >= max_source_frames:
                break
            should_take = source_index % stride == 0
            source_index += 1
            if not should_take:
                continue

            frame = decode_compressed_image(msg)
            source_height, source_width = frame.shape[:2]
            scale = THUMB_WIDTH / source_width
            thumb_height = max(1, round(source_height * scale))
            resized = cv2.resize(
                frame,
                (THUMB_WIDTH, thumb_height),
                interpolation=cv2.INTER_AREA,
            )
            if width is None or height is None:
                height, width = resized.shape[:2]
                process = open_ffmpeg_writer(
                    ffmpeg_path=ffmpeg_path,
                    output_path=tmp_path,
                    width=width,
                    height=height,
                    fps=THUMB_FPS,
                    crf=30,
                    overwrite=True,
                )
            assert process is not None
            process.stdin.write(resized.tobytes())
            frame_count += 1
    finally:
        close_ffmpeg_writer(process)

    replace_output(tmp_path, output_path, overwrite=overwrite)
    return VideoResult(
        name="thumb",
        path=str(output_path),
        skipped=False,
        frame_count=frame_count,
        fps=THUMB_FPS,
        duration_seconds=frame_count / THUMB_FPS if THUMB_FPS > 0 else 0.0,
        width=width,
        height=height,
        size_bytes=output_path.stat().st_size,
    )


def open_ffmpeg_writer(
    ffmpeg_path: str,
    output_path: Path,
    width: int,
    height: int,
    fps: float,
    crf: int,
    overwrite: bool,
) -> subprocess.Popen[bytes]:
    command = [
        ffmpeg_path,
        "-y" if overwrite else "-n",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "bgr24",
        "-s",
        f"{width}x{height}",
        "-r",
        f"{fps:.6f}",
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        "-f",
        "mp4",
        str(output_path),
    ]
    return subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )


def close_ffmpeg_writer(process: subprocess.Popen[bytes] | None) -> None:
    if process is None:
        return
    assert process.stdin is not None
    process.stdin.close()
    stderr = process.stderr.read().decode("utf-8", errors="replace") if process.stderr else ""
    return_code = process.wait()
    if return_code != 0:
        raise RuntimeError(f"ffmpeg failed with exit code {return_code}: {stderr.strip()}")


def replace_output(tmp_path: Path, output_path: Path, overwrite: bool) -> None:
    if not tmp_path.exists():
        raise RuntimeError(f"Expected ffmpeg output was not created: {tmp_path}")
    if output_path.exists():
        if not overwrite:
            tmp_path.unlink()
            print(f"  {output_path} 已存在，跳过")
            return
        output_path.unlink()
    tmp_path.replace(output_path)


def inspect_video_file(name: str, path: Path, skipped: bool = False) -> VideoResult:
    capture = cv2.VideoCapture(str(path))
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0) or None
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0) or None
    capture.release()
    return VideoResult(
        name=name,
        path=str(path),
        skipped=skipped,
        frame_count=frame_count,
        fps=fps,
        duration_seconds=frame_count / fps if fps > 0 else 0.0,
        width=width,
        height=height,
        size_bytes=path.stat().st_size if path.exists() else 0,
    )


def temp_mp4_path(output_path: Path) -> Path:
    return output_path.with_name(f"{output_path.stem}.tmp{output_path.suffix}")


def result_to_dict(result: VideoResult) -> dict[str, Any]:
    return {
        "name": result.name,
        "path": result.path,
        "skipped": result.skipped,
        "frame_count": result.frame_count,
        "fps": result.fps,
        "duration_seconds": result.duration_seconds,
        "width": result.width,
        "height": result.height,
        "size_bytes": result.size_bytes,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Build H.264 MP4 videos from robot camera topics."
    )
    parser.add_argument("--mcap", required=True, help="Path to one episode .mcap file.")
    parser.add_argument("--out", required=True, help="Episode output directory.")
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Regenerate existing video files.",
    )
    args = parser.parse_args()

    results = build_episode_videos(args.mcap, args.out, overwrite=args.overwrite)
    print("Summary:")
    print(json.dumps({key: result_to_dict(value) for key, value in results.items()}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
