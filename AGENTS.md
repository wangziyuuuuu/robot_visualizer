# Robot Visualizer Agent Guide

## 1. 整体架构

本项目用于可视化具身智能真机采集数据。数据按 `task -> date -> episode` 三级组织展示，整体链路分为三层：

1. 原始数据层：`raw_data/`
   - 存放每天采集得到的 ROS2 `.mcap` 文件，以及每个 episode 对应的同名 `.json` 元信息文件。
   - 原始数据通常体积较大，只保留在本地，不提交到版本库。

2. Python 预处理层：`python/` 和 `processed/`
   - `python/` 存放数据预处理脚本和工具模块。
   - 预处理职责包括 MCAP 解析、视频生成、action 时间序列生成、元信息规范化、manifest 生成等。
   - `processed/` 存放 Python 脚本生成的可视化产物。

3. 前端静态展示层：`visualizer/`
   - 使用原生 JS/HTML/CSS 实现，不依赖后端服务。
   - 通过 `python -m http.server` 启动本地静态服务后访问。
   - 前端读取 `processed/` 和 `visualizer/task_manifests/` 下的 JSON、视频、action 等静态资源。

## 2. 目录结构约定

```text
project_root/
├── raw_data/            # 原始 ROS2 mcap + 同名 json 元信息；已在 .gitignore 中忽略
├── processed/           # Python 预处理产物；已在 .gitignore 中忽略
├── python/              # Python 预处理脚本与工具模块
├── visualizer/
│   └── task_manifests/  # 前端按 task/date 加载的索引 JSON
├── AGENTS.md            # 项目约定、schema、已实现模块记录
└── README.md            # 面向人的项目简介和入口说明
```

### 目录用途

- `raw_data/`：放置原始采集文件。约定每个 episode 至少包含一个 `.mcap` 文件和一个同名 `.json` 元信息文件，例如 `episode_0001.mcap` 与 `episode_0001.json`。
- `processed/`：放置可重复生成的处理结果，例如标准化后的 `meta.json`、`action.json`、视频文件、缩略图、全局 manifest 等。
- `python/`：放置离线处理脚本。脚本应尽量拆分为可复用模块，并支持重复执行。
- `visualizer/`：放置静态网页入口、样式、脚本和前端索引文件。
- `visualizer/task_manifests/`：按 `task_id/date` 组织的前端数据索引，供页面增量加载某个任务某天的 episode 列表。

## 3. 核心数据 Schema 约定

### 3.1 raw episode JSON 任务字段

用途：每个 episode 的 raw JSON 自带任务、采集和元信息，是任务归类和日期归档的唯一来源，不再人工维护 `task_mapping.yaml`。

字段约定：

- `task_info.task_name`：前端展示用任务名称，并规范化为稳定的 `task_id` 目录名。缺失时使用 `unknown_task`。
- `task_info.description`：任务描述；缺失时可使用 `project_info.project_name` 作为描述。
- `bag_info.created_time`：采集创建时间，规范化为 `YYYY-MM-DD` 日期分组。
- `bag_info.bag_name`：用于推导 episode ID 和查找同名 `.mcap`。
- `operation_info.operator_name`、`operation_info.location`：写入标准化 `meta.json`。

示例：

```json
{
  "task_info": {
    "task_name": "倒水",
    "task_owner": "xxx"
  },
  "operation_info": {
    "location": "shanghai",
    "operator_name": "xxx"
  },
  "bag_info": {
    "bag_name": "R2026B63T0A9900010_20260721215558910_RAW.mcap",
    "bag_length_seconds": 20.4,
    "created_time": "2026-07-21-21:55:58"
  }
}
```

### 3.2 `processed/.../meta.json`

用途：描述单个 episode 的标准化元信息，供前端展示任务、日期、采集信息和相机列表等。

字段约定：

- `episode_id`：episode 唯一 ID。
- `task_id`：该 episode 归属的稳定任务 ID。
- `task_name`：前端展示用任务名称。
- `date`：采集日期，格式为 `YYYY-MM-DD`。
- `duration_seconds`：episode 时长，单位秒。
- `fps`：视频或轨迹帧率。
- `robot_id`：机器人 ID。
- `operator`：采集人员或操作员。
- `location`：采集地点。
- `created_time`：采集创建时间，ISO-like 字符串。
- `cameras`：该 episode 可用相机列表。

示例：

```json
{
  "episode_id": "R2026B63T0A9900010_20260721213335987_RAW",
  "task_id": "pour_water_v1",
  "task_name": "倒水",
  "date": "2026-07-21",
  "duration_seconds": 125.73,
  "fps": 30,
  "robot_id": "R2026B63T0A9900010",
  "operator": "xxx",
  "location": "shanghai",
  "created_time": "2026-07-21T21:33:35",
  "cameras": ["head_left", "head_right", "wrist_left", "wrist_right"]
}
```

### 3.3 `processed/.../action.json`

用途：描述单个 episode 的 14 维 action 时间序列，供产品方案中的视频旁坐标轴图表使用。当前预处理不再做末端位姿到相机画面的投影，也不再依赖 `CameraInfo` 或 `/tf_static`。

字段约定：

- `fps`：action 序列采样帧率，默认与 `head_left` 视频一致。
- `sample_source`：用于确定采样 fps 和时间轴的 topic。
- `euler_convention`：欧拉角约定。当前为 `xyz_extrinsic_radians`，由 `scipy.spatial.transform.Rotation.as_euler("xyz", degrees=False)` 生成。
- `gripper_source`：夹爪标量来源说明。当前左右分别使用 `/motion_target/target_position_gripper_left` 和 `/motion_target/target_position_gripper_right` 的 `JointState.position[0]`，并二值化为 `0/1`。
- `arms.left` / `arms.right`：左右臂 action 序列。
- `arms.<side>.t`：相对视频起点的时间戳，单位秒。
- `arms.<side>.position`：末端位置 `[[x, y, z], ...]`，直接来自 `PoseStamped.pose.position` 的 `base_link` 系坐标。
- `arms.<side>.rotation_rpy`：末端姿态 roll/pitch/yaw，单位弧度。
- `arms.<side>.gripper`：夹爪开合命令二值标量，`0`/`1`。

示例：

```json
{
  "fps": 30,
  "sample_source": "/hdas/camera_head/left_raw/image_raw_color/compressed",
  "euler_convention": "xyz_extrinsic_radians",
  "gripper_source": "left /motion_target/target_position_gripper_left JointState.position[0]; right /motion_target/target_position_gripper_right JointState.position[0]; binarized gripper command, values >=50 map to 1, values <50 map to 0; values already in [0, 1] use threshold 0.5",
  "arms": {
    "left": {
      "t": [0.0, 0.033333],
      "position": [[0.1, 0.2, 0.3], [0.11, 0.2, 0.3]],
      "rotation_rpy": [[0.0, 0.1, 0.2], [0.0, 0.1, 0.21]],
      "gripper": [1.0, 0.0]
    },
    "right": { "t": [], "position": [], "rotation_rpy": [], "gripper": [] }
  }
}
```

### 3.4 `visualizer/manifest.json`

用途：顶层 manifest，体积要小。前端先加载它，用来发现任务列表和每个任务下有哪些采集日期，再按需加载更细的 task manifest。

字段约定：

- `tasks`：任务列表。
- `tasks[].task_id`：稳定任务 ID。
- `tasks[].task_name`：前端展示用任务名称。
- `tasks[].description`：任务描述。
- `tasks[].dates`：该任务下有数据的采集日期列表。
- `tasks[].dates[].date`：采集日期，格式为 `YYYY-MM-DD`。
- `tasks[].dates[].episode_count`：该任务在该日期下的 episode 数量。

示例：

```json
{
  "tasks": [
    {
      "task_id": "pour_water_v1",
      "task_name": "倒水",
      "description": "抓取水杯，将水倒入指定容器",
      "dates": [
        { "date": "2026-07-21", "episode_count": 68 },
        { "date": "2026-07-22", "episode_count": 71 }
      ]
    }
  ]
}
```

### 3.5 `visualizer/task_manifests/<task_id>/<date>.json`

用途：描述某个任务在某个采集日期下的 episode 列表，用于前端按需加载。该文件可以比顶层 manifest 更详细，包含缩略视频、各相机视频和 action 文件路径。

路径约定：

```text
visualizer/task_manifests/<task_id>/<date>.json
```

字段约定：

- `task_id`：稳定任务 ID。
- `date`：采集日期，格式为 `YYYY-MM-DD`。
- `episodes`：该任务该日期下的 episode 列表。
- `episodes[].episode_id`：episode 唯一 ID。
- `episodes[].duration_seconds`：episode 时长，单位秒。
- `episodes[].thumb`：缩略视频或缩略图路径。当前示例使用 `thumb.mp4`。
- `episodes[].videos`：按相机名索引的视频路径。
- `episodes[].action`：该 episode 的 `action.json` 路径。

示例：

```json
{
  "task_id": "pour_water_v1",
  "date": "2026-07-21",
  "episodes": [
    {
      "episode_id": "R2026B63T0A9900010_20260721213335987_RAW",
      "duration_seconds": 125.73,
      "thumb": "../../../processed/tasks/pour_water_v1/2026-07-21/R2026.../thumb.mp4",
      "videos": {
        "head_left": ".../videos/head_left.mp4",
        "head_right": ".../videos/head_right.mp4",
        "wrist_left": ".../videos/wrist_left.mp4",
        "wrist_right": ".../videos/wrist_right.mp4"
      },
      "action": ".../action.json"
    }
  ]
}
```

## 4. 新模块记录约定

以后每完成一个新脚本或模块，都要在本文档末尾的「已实现模块」中追加一段简短记录，便于未来新会话快速了解当前进度。

记录应包含：

- 模块名
- 输入
- 输出
- 关键设计决策
- 已知限制

## 5. Python 处理脚本约定

Python 处理脚本必须设计为可重复执行、幂等。

具体要求：

- 同一批输入重复运行时，不应报错。
- 不应产生重复 episode、重复 manifest 条目或重复资源文件。
- 对已存在且内容一致的产物，应跳过或稳定覆盖。
- 对已存在但内容冲突的产物，应给出清晰提示，必要时提供显式覆盖参数。
- 生成文件路径应稳定，避免使用不可复现的随机文件名。
- 每日新增数据后，应能直接再次运行处理脚本完成增量更新。

## 6. Stage0~8 关键设计归档

- Stage0 项目结构：项目分为 `raw_data/` 原始数据、`python/` 离线预处理、`processed/` 可复现产物、`visualizer/` 纯静态前端四块。`raw_data/` 和 `processed/` 默认不提交。
- Stage1 MCAP 读取：使用 `rosbags` 读取 ROS2 rosbag2 MCAP，不依赖完整 ROS2 环境；第一版只处理标准 ROS2 消息，跳过 `hdas_msg/*` 和 `system_manager_msg/*` 自定义状态反馈消息；请求 topic 不存在时返回空结果，不中断批处理。
- Stage1 TF 探测结论：当前样例 `/tf_static` 去重后只有 4 条唯一边：`left_gripper_link -> arm_left`、`right_gripper_link -> arm_right`、`torso_link3 -> camera_head_left`、`torso_link3 -> camera_head_right`。`PoseStamped.header.frame_id` 为 `base_link`，四路 CameraInfo 的 `header.frame_id` 为空。
- Stage2 视频生成：四路 `CompressedImage` 解码为 H.264 + yuv420p MP4，fps 按 topic 实际 timestamp 计算；缩略视频使用 `head_left` 前约 8 秒，宽 320px，约 10fps；使用 `opencv-python` 解码 JPEG，`imageio-ffmpeg` 提供 ffmpeg/libx264，不要求系统安装 ffmpeg。
- Stage3 action 序列：产品方案已从视频 overlay 轨迹切换为视频旁边的 action 坐标轴图表；不再将末端 pose 投影到相机像素坐标，也不再需要 TF 静态外参、CameraInfo 内参或头部相机躯干运动学链路。
- Stage3 action 定义：14 维 action = 左臂 7 维 + 右臂 7 维；每臂 7 维为末端位置 xyz、末端姿态 roll/pitch/yaw、夹爪开合二值命令。位置直接读取 `/motion_control/pose_ee_arm_left/right` 的 `PoseStamped.pose.position`，姿态四元数转 `xyz_extrinsic_radians` 欧拉角，夹爪读取 `/motion_target/target_position_gripper_left/right` 的 `JointState.position[0]` 并二值化为 `0/1`。
- Stage4 meta 生成：任务归类直接来自 raw JSON 的 `task_info.task_name`，并规范化成 `task_id`；日期来自 `bag_info.created_time`；不再人工维护或读取 `config/task_mapping.yaml`。当前样例值仍可能是 `xxx` 占位符，前端会如实显示。
- Stage5 manifest 生成：前端顶层 manifest 保持轻量，只含 task/date/count；episode 详情按 `visualizer/task_manifests/<task_id>/<date>.json` 懒加载，资源路径从该 JSON 文件所在目录相对指向 `../../../processed/...`。
- Stage6 前端浏览：原生 HTML/CSS/JS，无框架和构建工具；hash 路由实现任务、日期、episode 三层视图；episode 宫格每页 6 个，缩略视频只播放当前视口可见项，切页/离开时移除 `src`。
- Stage7 详情弹窗：点击 episode 打开全屏 overlay，左侧显示四路同步视频，右侧显示左右臂 action 图表；`head_left` 为 master，其它三路 follow play/pause/seek；每 250ms 做漂移检查，超过 0.15s 强制对齐；Plotly 图表在打开详情时一次性绘制完整曲线，播放/拖动时只用 `Plotly.restyle`/`Plotly.relayout` 更新当前 marker 和夹爪时间参考线。
- Stage7 seek 兼容：由于部分 `python -m http.server` 不支持视频 Range 请求，详情页会把当前 episode 四路视频 fetch 成 Blob URL，以保证 seek bar 可用；关闭时 pause、清空 `src`、revoke Blob URL。
- Stage8 一键流程：`python/run_all.py` 串联发现 episode、并行生成视频和 action、生成 meta、刷新 manifest。默认在提交 worker 前检查 `action.json`、`thumb.mp4` 和四路视频是否齐全，已完成的 episode 不进入视频/action 子进程；缺失产物的 episode 才进入重处理，`--overwrite` 时仍全量重做。

## 已实现模块

### `python/mcap_reader.py`

- 模块名：MCAP 读取基础库。
- 输入：ROS2 rosbag2 `.mcap` 文件路径，以及需要读取的 topic 列表。
- 输出：按时间戳排序的标准 ROS2 消息迭代结果、BGR 图像数组、CameraInfo 摘要字典、`/tf_static` transform 列表、topic 统计信息。
- 关键设计决策：使用 `rosbags` 读取 MCAP，不依赖完整 ROS2 环境；第一版明确跳过 `hdas_msg/*` 和 `system_manager_msg/*` 自定义消息类型；请求 topic 不存在时返回空结果，不抛异常，便于批量处理 episode。
- 已知限制：`decode_compressed_image` 需要额外安装 `opencv-python`；当前只反序列化标准 ROS2 消息类型，暂不解析自定义机器人状态反馈消息；`read_camera_info` 和 `read_tf_static` 目前只被 `inspect_bag.py` 等调试检查入口使用，不再被预处理生成链路调用，是历史相机投影功能保留下来的通用工具函数。

### `python/inspect_bag.py`

- 模块名：MCAP 命令行检查脚本。
- 输入：单个 ROS2 `.mcap` 文件或 rosbag 目录路径。
- 输出：topic 类型、消息条数、起止时间戳、`/tf_static` 列表和树状结构、相机内参摘要、PoseStamped frame_id 到相机 frame_id 的 TF 连通性探测结果。
- 关键设计决策：topic 统计只读 raw message，不反序列化自定义消息；TF 链检查使用 `/tf_static` 建无向图，并用 PoseStamped 的 `header.frame_id` 与 CameraInfo 的 `header.frame_id` 作为链路端点；链路不通时明确输出缺失端点或缺失的静态外参/手眼标定连接。
- 已知限制：当前只检查静态 TF 连通性，不读取 `/tf` 动态变换；如果 CameraInfo 或 PoseStamped 缺失，将无法确认链路端点。

### `python/build_action_series.py`

- 模块名：episode 14 维 action 时间序列生成脚本。
- 输入：单个 ROS2 `.mcap` 文件、episode 输出目录、`/motion_control/pose_ee_arm_left/right`、`/motion_target/target_position_gripper_left/right`、用于确定视频 fps 的相机图像 topic。
- 输出：`output_dir/action.json`，包含 `fps`、`sample_source`、`euler_convention`、`gripper_source`，以及左右臂的 `t`、`position`、`rotation_rpy`、`gripper` 序列。
- 关键设计决策：核心函数为 `build_episode_action(mcap_path, output_dir, overwrite=False)`；默认使用 `head_left` 图像 topic 的时间戳计算视频 fps 和采样数量，左右臂 pose 与 gripper command 按最近邻对齐到该时间轴；末端位置直接使用 `PoseStamped.pose.position` 的 `base_link` 系坐标，不做坐标变换；姿态使用 scipy `Rotation.as_euler("xyz", degrees=False)` 输出 `xyz_extrinsic_radians`；夹爪标量读取左右 `/motion_target/target_position_gripper_*` 的 `JointState.position[0]`，源值为 `0/100` 时映射为 `0/1`，源值已在 `[0,1]` 时按 0.5 阈值保持二值语义；已有输出若 `gripper_source` 为当前版本且未显式 `--overwrite` 时跳过，旧来源 action 会自动重建。
- 已知限制：如果某侧 `/motion_target/target_position_gripper_*` 没有消息，该侧 gripper 序列会保持 `null`，不会 fallback 到 `/hdas/feedback_gripper_*` 的连续反馈位置。

### `python/build_videos.py`

- 模块名：episode 四路相机视频生成脚本。
- 输入：单个 ROS2 `.mcap` 文件、四路 `sensor_msgs/msg/CompressedImage` 图像 topic、输出目录。
- 输出：`output_dir/videos/head_left.mp4`、`head_right.mp4`、`wrist_left.mp4`、`wrist_right.mp4`，以及基于 `head_left` 前约 8 秒生成的轻量 `output_dir/thumb.mp4`。
- 关键设计决策：每路 topic 先扫描消息时间戳并按 `(message_count - 1) / duration_seconds` 计算实际 fps；使用 `opencv-python` 解码 JPEG，使用 `imageio-ffmpeg` 提供的 ffmpeg/libx264 通过 rawvideo stdin 直接编码 H.264 MP4，输出 `yuv420p` 和 `+faststart` 以兼容 Chrome/Safari；缩略视频等比缩放到 320px 宽，目标 10fps，并跳帧控制体积；已有文件且 `overwrite=False` 时直接跳过；多 episode 并行由 `python/run_all.py` 统一调度。
- 已知限制：需要安装 `numpy`、`opencv-python` 和 `imageio-ffmpeg`；当前视频按恒定 fps 写入，没有保留原始逐帧可变时间戳。

### `python/build_meta.py`

- 模块名：episode 任务归类与标准化元信息生成脚本。
- 输入：`raw_data/<episode_id>.json`、`processed` 输出根目录。
- 输出：`processed/tasks/<task_id>/<date>/<episode_id>/meta.json`，包含 episode ID、任务 ID/名称、日期、时长、fps、机器人 ID、operator、location、created_time 和四路相机列表。
- 关键设计决策：真实任务归类直接使用 raw JSON 的 `task_info.task_name`，并通过稳定规范化规则生成 `task_id`；采集日期来自 `bag_info.created_time`；`scan_and_build_all` 会遍历 `raw_data` 顶层所有 episode JSON，顺便创建目标 episode 目录；`fps` 优先从目标 episode 目录已有 `videos/*.mp4` 读取，读不到则写 `null`，不阻断处理；输出内容一致时跳过，保持幂等。
- 已知限制：当前只扫描 `raw_data` 顶层 `<episode_id>.json`。

### `python/build_manifest.py`

- 模块名：前端静态 manifest 生成脚本。
- 输入：`processed/tasks/<task_id>/<date>/<episode_id>/` 目录树、`visualizer` 输出目录。
- 输出：轻量顶层 `visualizer/manifest.json`，以及按任务日期拆分的 `visualizer/task_manifests/<task_id>/<date>.json`。
- 关键设计决策：每次全量扫描并覆盖生成 manifest，不做增量；顶层 manifest 只包含 task/date/episode_count，task_name 和 description 从 `meta.json` 读取；task 按 `task_id` 排序，date 按升序排序，episode 按 `episode_id` 升序排序；详情 manifest 中的 thumb、videos、action 路径使用从 `visualizer/task_manifests/<task_id>/<date>.json` 所在目录出发的相对路径，例如 `../../../processed/tasks/...`；生成前清理旧的 `task_manifests/*/*.json`，避免删除 `.gitkeep`；同一个 episode 因历史 task_id 迁移留下多份 meta 时，按 `meta.json` 修改时间选择最新记录，避免前端重复显示。
- 已知限制：脚本只扫描包含 `meta.json` 的 episode 目录；如果对应视频、缩略视频或 action 文件缺失，会打印 warning 但仍生成规范路径，不中断构建。

### `visualizer/index.html`、`visualizer/styles.css`、`visualizer/app.js`

- 模块名：原生静态前端三级浏览与 episode 详情界面。
- 输入：`visualizer/manifest.json` 和按需懒加载的 `visualizer/task_manifests/<task_id>/<date>.json`。
- 输出：任务列表、日期列表、episode 分页宫格三层视图；每页最多 6 个 episode 缩略视频卡片；点击 episode 后打开全屏 overlay 详情视图。
- 关键设计决策：不使用框架或构建工具，采用 hash 路由和显示/隐藏切换；任务视图只加载顶层 manifest，日期点击后才 fetch 对应 task/date manifest；task manifest 内媒体路径按其 JSON 文件所在目录解析，确保 `../../../processed/...` 指向正确资源；episode 翻页在前端内存中切片；缩略视频使用 `IntersectionObserver` 只播放可见元素，切页或离开页面时暂停并移除 `src` 释放资源；详情 overlay 打开时加载四路视频和 `action.json`，左侧为 2x2 视频宫格，右侧为左臂/右臂两列 action 图表，每列包含 position 3D、rotation 3D、gripper 2D；详情页以 `head_left` 为 master video，同步其它三路 play/pause，seek 时四路一起跳转，并每 250ms 检查 follower 与 master 的时间差，超过 0.15s 就强制对齐；详情页视频通过 Blob URL 播放，规避简单 HTTP server 不支持 Range 时 MP4 无法 seek 的问题；Plotly 完整曲线只在打开详情时 `newPlot`，播放时用 `restyle` 更新当前点，用 `relayout` 更新 gripper 图的当前时间竖线。
- 已知限制：主流浏览器可能禁止双击 `index.html` 后通过 `file://` fetch 本地 JSON；推荐从项目根目录运行 `python -m http.server` 后访问 `/visualizer/`。

### `python/run_all.py`

- 模块名：端到端预处理流水线入口。
- 输入：`raw_data/`、`processed/` 和 `visualizer/` 路径。
- 输出：完整刷新后的 `processed/tasks/...` episode 产物、`meta.json`、`visualizer/manifest.json` 和 `visualizer/task_manifests/...`。
- 关键设计决策：先扫描 raw JSON 并按 `task_info.task_name` 和 `bag_info.created_time` 计算目标 `processed/tasks/<task_id>/<date>/<episode_id>/` 目录；提交 worker 前用 `action.json`、`thumb.mp4` 和四路视频文件判断重处理产物是否完整，完整的 episode 直接跳过视频/action 阶段；缺失产物的 episode 才进入 `ProcessPoolExecutor`，并在同一子进程内顺序生成视频和 action；重用 `build_videos`、`build_action_series`、`build_meta`、`build_manifest` 的幂等逻辑；支持 `--workers`、`--overwrite`。
- 已知限制：当前只扫描 `raw_data` 顶层 episode JSON；如果 JSON 存在但找不到同名 MCAP，会 warning 并跳过视频/action 重处理，meta/manifest 阶段仍按已有数据继续。
