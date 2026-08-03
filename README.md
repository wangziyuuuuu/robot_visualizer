# Robot Visualizer

Robot Visualizer 是一个用于浏览具身智能真机采集 episode 数据的纯静态可视化工具。项目把本地 ROS2 MCAP 数据整理成 `task -> date -> episode` 三层结构，离线生成四路相机视频、14 维 action 时间序列和前端索引文件，然后通过原生 HTML/CSS/JS 页面浏览。

本项目不依赖后端服务。数据预处理在本地 Python 脚本中完成，前端只读取已经生成好的 JSON、MP4 和 action 文件。

## Features

- 按任务、日期、episode 三级浏览采集数据。
- 自动从 raw episode JSON 中读取 `task_info.task_name` 和 `bag_info.created_time` 完成任务归类。
- 从 ROS2 MCAP 中生成四路 H.264 MP4：
  - `head_left`
  - `head_right`
  - `wrist_left`
  - `wrist_right`
- 自动生成轻量缩略视频 `thumb.mp4`，用于 episode 网格预览。
- 生成左右臂 14 维 action 时间序列：
  - 左臂 7 维：位置 xyz、姿态 roll/pitch/yaw、夹爪值
  - 右臂 7 维：位置 xyz、姿态 roll/pitch/yaw、夹爪值
- 详情页支持四路视频同步播放、暂停、倍速和 seek。
- 详情页用 Plotly 展示左右臂 position 3D、rotation 3D、gripper 2D 图表。
- `run_all.py` 支持增量处理：已生成完整视频/action 的 episode 不再进入重处理 worker。

## Project Structure

```text
project_root/
├── raw_data/                         # 原始 ROS2 mcap + 同名 json，本地大文件
├── processed/                        # Python 预处理产物，可重复生成
│   └── tasks/<task_id>/<date>/<episode_id>/
│       ├── meta.json
│       ├── action.json
│       ├── thumb.mp4
│       └── videos/
│           ├── head_left.mp4
│           ├── head_right.mp4
│           ├── wrist_left.mp4
│           └── wrist_right.mp4
├── python/                           # 离线预处理脚本
│   ├── mcap_reader.py
│   ├── inspect_bag.py
│   ├── build_videos.py
│   ├── build_action_series.py
│   ├── build_meta.py
│   ├── build_manifest.py
│   └── run_all.py
├── visualizer/                       # 纯静态前端
│   ├── index.html
│   ├── styles.css
│   ├── app.js
│   ├── manifest.json
│   └── task_manifests/<task_id>/<date>.json
├── requirements.txt
├── AGENTS.md
└── README.md
```

`raw_data/` 和 `processed/` 默认不提交到版本库。`processed/` 中的内容都应该可以通过 Python 预处理脚本重新生成。

## Installation

建议使用 Python 3.10+。

```powershell
python -m pip install -r requirements.txt
```

当前依赖：

```text
imageio-ffmpeg
numpy
opencv-python
rosbags
scipy
```

不需要额外安装系统 ffmpeg。视频编码使用 `imageio-ffmpeg` 自带的 ffmpeg/libx264。

## Prepare Raw Data

把原始 episode 数据放入 `raw_data/`。推荐结构：

```text
raw_data/
├── <episode_id>.json
└── <episode_id>/
    ├── <episode_id>.mcap
    └── metadata.yaml
```

示例：

```text
raw_data/
├── R2026B63T0A9900010_20260721215558910_RAW.json
└── R2026B63T0A9900010_20260721215558910_RAW/
    ├── R2026B63T0A9900010_20260721215558910_RAW.mcap
    └── metadata.yaml
```

raw JSON 中用于归类和展示的核心字段：

```json
{
  "project_info": {
    "project_name": "base_ball"
  },
  "task_info": {
    "task_name": "base_ball",
    "task_owner": "xxx"
  },
  "operation_info": {
    "location": "shanghai",
    "operator_name": "xxx"
  },
  "bag_info": {
    "bag_name": "R2026B63T0A9900010_20260728175706421_RAW.mcap",
    "bag_length_seconds": 46.53,
    "created_time": "2026-07-28-17:57:06"
  }
}
```

字段含义：

- `task_info.task_name`：任务名称，同时会被规范化成 `task_id` 目录名。
- `task_info.description`：任务描述；缺失时使用 `project_info.project_name`。
- `bag_info.created_time`：采集时间，用于生成日期分组 `YYYY-MM-DD`。
- `bag_info.bag_name`：用于推导 episode ID 和查找同名 `.mcap`。
- `bag_info.bag_length_seconds`：episode 时长。
- `operation_info.operator_name`、`operation_info.location`：写入 `meta.json`。

## Run Preprocessing

从项目根目录执行：

```powershell
python python\run_all.py
```

常用参数：

```powershell
python python\run_all.py --workers 4
python python\run_all.py --overwrite
```

`run_all.py` 会执行完整流水线：

1. 扫描 `raw_data/*.json`，发现 episode。
2. 根据 `task_info.task_name` 和 `bag_info.created_time` 计算输出目录。
3. 检查重处理产物是否完整：
   - `action.json`
   - `thumb.mp4`
   - `videos/head_left.mp4`
   - `videos/head_right.mp4`
   - `videos/wrist_left.mp4`
   - `videos/wrist_right.mp4`
4. 只有缺少上述产物的 episode 才进入视频/action worker。
5. 生成或刷新 `meta.json`。
6. 生成 `visualizer/manifest.json`。
7. 生成 `visualizer/task_manifests/<task_id>/<date>.json`。

默认模式适合每天增量更新。如果历史 episode 已经处理完整，脚本会输出类似：

```text
Discovered 2000 episode(s).
Heavy processing needed: 200 episode(s).
Already complete: 1800 episode(s).
```

如果传入 `--overwrite`，所有 episode 都会重新生成视频和 action。

## Run Visualizer

从项目根目录启动静态服务：

```powershell
python -m http.server 8000
```

浏览器打开：

```text
http://127.0.0.1:8000/visualizer/
```

不建议直接双击 `visualizer/index.html`，因为浏览器通常会限制 `file://` 下读取本地 JSON。

## Python Scripts

### `python/run_all.py`

端到端入口。负责发现 raw episode、增量判断、并行调度视频/action 生成、刷新 meta 和 manifest。

### `python/mcap_reader.py`

MCAP 读取基础库。使用 `rosbags` 打开 ROS2 rosbag2 MCAP，不依赖完整 ROS2 环境。当前主流程只处理标准 ROS2 消息，跳过 `hdas_msg/*` 和 `system_manager_msg/*` 自定义消息。

### `python/build_videos.py`

从四路 `sensor_msgs/msg/CompressedImage` topic 解码并生成浏览器可播放的 H.264 MP4。缩略视频来自 `head_left` 前约 8 秒，宽度约 320px，目标 10fps。

### `python/build_action_series.py`

生成 `action.json`。当前 action 不做相机投影，也不依赖 CameraInfo 或 `/tf_static`。

每只臂 7 维：

```text
position xyz + rotation roll/pitch/yaw + gripper
```

数据来源：

- 左臂 pose：`/motion_control/pose_ee_arm_left`
- 右臂 pose：`/motion_control/pose_ee_arm_right`
- 左夹爪命令：`/motion_target/target_position_gripper_left`
- 右夹爪命令：`/motion_target/target_position_gripper_right`
- 时间轴默认使用 `head_left` 图像 topic 的 timestamp/fps

### `python/build_meta.py`

从 raw JSON 生成标准化 `meta.json`，包括 episode ID、task ID、task name、date、duration、fps、robot ID、operator、location、created time 和 camera 列表。

### `python/build_manifest.py`

扫描 `processed/tasks/.../meta.json`，生成前端索引：

- `visualizer/manifest.json`
- `visualizer/task_manifests/<task_id>/<date>.json`

顶层 manifest 只保存任务、日期和数量；episode 详情按需从 task manifest 加载。

### `python/inspect_bag.py`

独立调试脚本。用于检查 MCAP topics、消息数量、CameraInfo、`/tf_static` 和 TF 连通性。它不在 `run_all.py` 主链路中调用。

示例：

```powershell
python python\inspect_bag.py raw_data\<episode_id>\<episode_id>.mcap
```

## Frontend Logic

前端位于 `visualizer/`，无构建步骤。

- `index.html`：页面结构、详情弹窗、四路视频容器和 action 图表容器。
- `styles.css`：任务页、日期页、episode 网格、详情页和响应式布局样式。
- `app.js`：hash 路由、manifest 加载、分页、缩略视频懒播放、详情页视频同步和 Plotly 图表更新。

前端加载顺序：

1. 加载 `visualizer/manifest.json`。
2. 显示任务列表。
3. 点击任务后显示日期列表。
4. 点击日期后加载 `visualizer/task_manifests/<task_id>/<date>.json`。
5. 显示 episode 网格。
6. 点击 episode 后加载四路视频和 `action.json`，打开详情页。

详情页同步逻辑：

- `head_left` 是 master video。
- 其它三路视频跟随 master 的 play、pause 和 seek。
- 每 250ms 检查 follower 与 master 的时间差。
- 如果差值超过 0.15s，强制对齐。
- 为兼容部分简单 HTTP server 的 Range 请求问题，详情页会把四路视频 fetch 成 Blob URL。


## FAQ

### Do I need to install system ffmpeg?

No. `imageio-ffmpeg` provides the ffmpeg binary used by `build_videos.py`.

### Why does the detail page use Blob URLs for video?

Some `python -m http.server` environments do not handle video Range requests as browsers expect. When that happens, MP4 seek may fail. The detail page fetches the four videos as Blob URLs so the synchronized seek bar works reliably.

### Why is an episode missing from the page?

Check these items:

1. `raw_data/<episode_id>.json` exists.
2. The matching `.mcap` exists under `raw_data/<episode_id>/` or directly under `raw_data/`.
3. `python python\run_all.py` has been run.
4. `visualizer/manifest.json` and `visualizer/task_manifests/<task_id>/<date>.json` were regenerated.
5. The raw JSON has a valid `task_info.task_name`; otherwise it will be grouped as `unknown_task`.

### Why does `run_all.py` still scan all raw data?

The script scans all raw JSON to keep meta and manifest complete, but it does not submit every episode to heavy video/action processing. Before starting workers, it checks whether `action.json`, `thumb.mp4`, and all four videos already exist. Complete episodes are skipped before worker submission.

### The 3D trajectory seems mismatched with the real motion. What should I do?

The Plotly 3D coordinate axes can be rotated interactively in the browser. If the trajectory appears inconsistent at first but matches the real motion after rotating the 3D axes, the data may be correct and only the default camera view is not ideal.

The default 3D view is configured in `visualizer/app.js`:

```js
const ACTION_3D_CAMERAS = {
  left: {
    position: {
      eye: { x: -1.75, y: -0.45, z: 0.25 },
    },
    rotation: {
      eye: { x: -1.75, y: -0.45, z: 0.25 },
    },
  },
  right: {
    position: {
      eye: { x: 1.75, y: 0.45, z: 0.25 },
    },
    rotation: {
      eye: { x: 1.75, y: 0.45, z: 0.25 },
    },
  },
};
```

可以修改其中的 `eye.x`、`eye.y`、`eye.z` 来调整 position/rotation 图表的默认观察方向。改完后刷新页面即可看到新的默认视角。

### Does action use CameraInfo or `/tf_static`?

No. Current action charts directly use end-effector pose in `base_link` plus binarized gripper command. `CameraInfo` and `/tf_static` are only used by `inspect_bag.py` for debugging and checking old camera projection assumptions.

## Notes

- `raw_data/` 和 `processed/` 是本地数据目录，默认不提交。
- 如果任务名在 raw JSON 中变化，同一个 episode 可能会出现在新的 task 目录下。重新运行 `run_all.py` 后 manifest 会选择最新的 `meta.json` 记录。
- 如果你确认旧任务目录已经不再需要，可以手动删除旧 `processed/tasks/<old_task_id>/...` 产物。
