# 视觉感知数据传递链路完整追踪

本文档从"物体在 MuJoCo 世界中的位置"出发，完整追踪数据如何经过 Server 变换为极坐标、通过网络发送给 Client、再被 Client 解析并还原为全局坐标的全过程。

---

## 1. 全局概览

```
┌──────────── Server (simulation.py) ────────────┐    ┌──────── Client (dancer-mujocosim) ────────┐
│                                                 │    │                                            │
│  MuJoCo 世界中的物体位置 (obj_pos)              │    │                                            │
│       │                                         │    │                                            │
│       │  ① 收集所有可见标记的世界坐标           │    │                                            │
│       ▼                                         │    │                                            │
│  obj_pos: (3, N) 矩阵                          │    │                                            │
│       │                                         │    │                                            │
│       │  ② 获取本 agent 相机的世界位姿          │    │                                            │
│       │     camera_pos, camera_rot              │    │                                            │
│       │                                         │    │                                            │
│       │  ③ 变换到相机坐标系                     │    │                                            │
│       │     local = R_cam^T * (obj - cam_pos)   │    │                                            │
│       ▼                                         │    │                                            │
│  local_obj_pos: (3, N) 相机坐标系               │    │                                            │
│       │                                         │    │                                            │
│       │  ④ 转为极坐标 (dist, az, el)            │    │                                            │
│       │  ⑤ 视野过滤 ±60°                       │    │                                            │
│       │  ⑥ 截断为 2 位小数                      │    │                                            │
│       ▼                                         │    │                                            │
│  S-expression 编码                              │    │                                            │
│  (See (B (pol 5.2 -15.3 -2.1))                 │    │                                            │
│       (l_luf (pol 10.5 45.0 0.0)) ...)         │ →  │  接收 TCP 消息                              │
│                                                 │ 网  │       │                                    │
│                                                 │ 络  │       │  ⑦ S-expression 解析               │
│                                                 │    │       ▼                                    │
│                                                 │    │  perception_dict['See'] 结构化数据          │
│                                                 │    │       │                                    │
│                                                 │    │       │  ⑧ 极坐标→笛卡尔（相机坐标系）    │
│                                                 │    │       │     deg_sph2cart()                  │
│                                                 │    │       ▼                                    │
│                                                 │    │  local_cartesian_3d (相机坐标系)            │
│                                                 │    │       │                                    │
│                                                 │    │       │  ⑨ 相机坐标系→全局坐标系          │
│                                                 │    │       │     rel_to_global_3d()              │
│                                                 │    │       ▼                                    │
│                                                 │    │  world.ball_pos (全局坐标系)                │
└─────────────────────────────────────────────────┘    └────────────────────────────────────────────┘
```

---

## 2. Server 端详细过程

### 步骤①：收集所有可见标记的世界坐标

**源码**：`simulation.py:341-352`

```python
# 世界标记（球、旗杆、球门柱等）
n_world_markers = len(self._world_markers)
obj_markers = list(self._world_markers)

# 所有 agent 的身体标记（head-vismarker, lfoot-vismarker 等）
for player in agents:
    obj_markers.extend(player.markers)

# 获取所有标记在世界坐标系中的位置
n_markers = len(obj_markers)
obj_pos = np.zeros((3, n_markers), dtype=np.float64)
for idx, site in enumerate(obj_markers):
    obj_pos[:, idx] = self._mj_data.site(site[0]).xpos.astype(np.float64)
```

**世界标记来源**（`soccer_sim.py:138-396`）：
- 球：`B-vismarker`（在 `world.xml` 中定义，位于球体中心）
- 场地地标（在 `_create_world()` 中动态添加）：
  - 角旗：`l_luf`, `l_llf`, `l_ruf`, `l_rlf`（场地四角）
  - 中线交叉：`t_cuf`, `t_clf`（中线与边线交点）
  - 中圈：`x_cuc`, `x_clc`
  - 罚球点：`p_lpm`, `p_rpm`
  - 球门柱顶端：`g_lup`, `g_llp`, `g_rup`, `g_rlp`
  - 禁区线交点等
- 每个标记名自动加 `-vismarker` 后缀存储为 MuJoCo site

**Agent 身体标记来源**（`sim_agent.py:69-71`）：
- T1：`head-vismarker`, `lfoot-vismarker`, `rfoot-vismarker`
- PiPlus：**无**（robot.xml 中没有定义任何 `-vismarker` site）

### 步骤②：获取相机位姿

**源码**：`simulation.py:407-412`

```python
# 获取当前 agent 的相机 site
camera_site = self._mj_data.site(agent.agent_id.prefix + 'camera')

# camera_pos: 相机在世界坐标系中的 (x, y, z) 位置
camera_pos = camera_site.xpos.astype(np.float64)     # shape (3,)

# camera_rot: 相机坐标系的三个轴在世界坐标系中的方向
# 列向量分别是相机的 X轴(前), Y轴(左), Z轴(上) 在世界坐标系中的方向
camera_rot = camera_site.xmat.astype(np.float64).reshape((3, 3))  # shape (3,3)
```

**关键差异**：
- **T1**：相机在 `H2` body 中，经过 `AAHead_yaw`（yaw）和 `Head_pitch`（pitch）两个关节，MuJoCo 正向运动学自动计算出 `camera_site.xpos` 和 `camera_site.xmat`，包含头部关节旋转
- **PiPlus**：相机直接在 `torso` body 中，`camera_site` 的位姿完全由躯干 freejoint 决定，没有额外旋转

### 步骤③：世界坐标 → 相机坐标

**源码**：`simulation.py:414-415`

```python
local_obj_pos = np.matmul(camera_rot.T, obj_pos - camera_pos[:, np.newaxis])
```

**数学含义**：
```
v_cam = R_cam^T * (P_world - P_cam_world)
```

其中：
- `P_world`：物体在世界坐标系中的位置
- `P_cam_world`：相机在世界坐标系中的位置
- `R_cam`：相机旋转矩阵（列向量是相机 X/Y/Z 轴在世界坐标系下的方向）
- `R_cam^T`：旋转矩阵的转置 = 逆旋转，把世界坐标系向量投影到相机坐标系

**变换后的坐标系**：
```
相机坐标系（右手坐标系）：
  X 轴 → 相机正前方
  Y 轴 → 相机左方
  Z 轴 → 相机正上方
```

### 步骤④：笛卡尔 → 极坐标

**源码**：`simulation.py:417-421`

```python
# 方位角：X-Y 平面内的角度，atan2(Y, X)
# 正前方=0°, 左=+, 右=-
azimuths = trunc2_vec(np.degrees(np.atan2(local_obj_pos[1], local_obj_pos[0])))

# 欧氏距离
distances = np.linalg.norm(local_obj_pos, axis=0)

# 仰角：asin(Z / distance)
# 水平=0°, 上=+, 下=-
elevations = trunc2_vec(np.degrees(np.asin(local_obj_pos[2] / distances)))

# 距离也截断
distances = trunc2_vec(distances)
```

**极坐标几何关系**：
```
          Z (上)
          |   / 目标
          |  /
  仰角 el |/
          +───────X (正前方)
         /
        / 方位角 az
       Y (左方)

distance  = sqrt(X² + Y² + Z²)
azimuth   = atan2(Y, X)       → 左正右负
elevation = asin(Z / distance) → 上正下负
```

**截断精度**：`trunc2_vec` 截断到 2 位小数（`int(val * 100) / 100.0`），引入最大 0.005° 的截断误差。

### 步骤⑤：视野过滤

**源码**：`simulation.py:425-428`

```python
half_horizontal_range = 60  # 水平 ±60°
half_vertical_range = 60    # 垂直 ±60°
obj_visibility = (
    (azimuths >= -half_horizontal_range) &
    (azimuths <= half_horizontal_range) &
    (elevations >= -half_vertical_range) &
    (elevations <= half_vertical_range)
)
```

**重要**：
- 不考虑遮挡（透视视觉）
- 不考虑距离衰减
- 无噪声模型（`# TODO: Apply sensor noise`）
- 无检测数量上限

### 步骤⑥：编码为 S-expression 并发送

**源码**：`simulation.py:430-443` → `perceptions.py` → `perception_encoder.py`

球和地标编码为：
```lisp
(B (pol 5.20 -15.30 -2.10))
(l_luf (pol 10.50 45.00 0.00))
(g_rup (pol 17.55 -3.33 4.31))
```

其他机器人编码为（仅当该机器人有 vismarker 时）：
```lisp
(P (team teamRed)(id 1)
   (head-vismarker (pol 16.98 -0.21 3.19))
   (lfoot-vismarker (pol 16.95 -0.51 1.32))
   (rfoot-vismarker (pol 17.01 0.10 1.28)))
```

整体包装为：
```lisp
(See (B (pol ...))(l_luf (pol ...))(P (team ...)(id ...)(...))...)
```

通过 TCP 发送：先发 4 字节长度头，再发 UTF-8 编码的消息体。

---

## 3. Client 端详细过程

### 步骤⑦：接收并解析 S-expression

**源码**：`server.py:72-102` → `world_parser.py:150-263`

```python
# server.py: 接收 TCP 消息
msg_size = int.from_bytes(self.__rcv_buffer[:4], byteorder="big")
self.__socket.recv_into(self.__rcv_buffer, nbytes=msg_size)
self.world_parser.parse(message=self.__rcv_buffer[:msg_size].decode())
```

```python
# world_parser.py: 解析 See 部分
# 对于球：{"type": "B", "pol": [5.20, -15.30, -2.10]}
# 对于地标：{"type": "l_luf", "pol": [10.50, 45.00, 0.00]}
# 对于机器人：{"type": "P", "team": "teamRed", "id": 1,
#              "head-vismarker": [16.98, -0.21, 3.19],
#              "lfoot-vismarker": [16.95, -0.51, 1.32]}
```

**注意**：`pol` 数组的顺序是 `[distance, azimuth, elevation]`。

### 步骤⑧：极坐标 → 笛卡尔坐标（仍在相机坐标系中）

**源码**：`math_ops.py:18-23`

```python
def deg_sph2cart(spherical_vec):
    r = spherical_vec[0]              # 距离 (m)
    h = spherical_vec[1] * pi / 180   # 方位角 → 弧度
    v = spherical_vec[2] * pi / 180   # 仰角 → 弧度

    x = r * cos(v) * cos(h)   # 前向分量
    y = r * cos(v) * sin(h)   # 左向分量
    z = r * sin(v)             # 上向分量

    return np.array([x, y, z])
```

这是标准球坐标反变换，结果 `[x, y, z]` 是**目标相对于相机原点**的向量，坐标系与 Server 端的相机坐标系 `{C}` 一致。

### 步骤⑨：相机坐标系 → 全局坐标系

**源码**：`world_parser.py:96-148` 调用 `math_ops.py:54-61`

```python
# 对于球（world_parser.py:102-112）：
polar_coords = np.array(seen_object['pol'])           # [dist, az, el]
local_cartesian_3d = MathOps.deg_sph2cart(polar_coords)  # 相机坐标系下的笛卡尔

world.ball_pos = MathOps.rel_to_global_3d(
    local_pos_3d=local_cartesian_3d,
    global_pos_3d=world.global_position,              # ← 躯干（Pelvis）全局位置
    global_orientation_quat=robot.global_orientation_quat  # ← 躯干四元数
)
```

```python
# rel_to_global_3d 的实现（math_ops.py:54-61）：
def rel_to_global_3d(local_pos_3d, global_pos_3d, global_orientation_quat):
    rotation = Rotation.from_quat(global_orientation_quat)  # scipy: [x, y, z, w]
    rotated_vec = rotation.apply(local_pos_3d)
    global_pos = global_pos_3d + rotated_vec
    return global_pos
```

**这里有两个近似误差**（当头部有偏转时，仅影响 T1）：

#### 误差 1：旋转方向错误

| | 正确做法 | 当前实现 |
|---|---|---|
| 用来旋转的矩阵 | 相机在世界坐标系中的旋转 `R_cam` | 躯干在世界坐标系中的旋转 `R_torso` |

正确公式：`P_world = P_cam + R_cam · v_cam`
实际公式：`P_world = P_pelvis + R_torso · v_cam`

当 T1 头部 yaw/pitch 不为零时，`R_cam ≠ R_torso`，旋转方向有偏差。
PiPlus 因为没有头部关节，`R_cam ≈ R_torso`（仅差相机 site 的小偏移引入的微小差异），所以**此误差对 PiPlus 几乎不存在**。

#### 误差 2：平移原点错误

| | 正确做法 | 当前实现 |
|---|---|---|
| 原点位置 | 相机 site 的世界坐标 `camera_pos` | Pelvis 的世界坐标 `global_position` |

对于 T1（头部零位时）：
```
camera_pos ≈ pelvis_pos + [0.1125, 0, 0.4249]  （前向 11cm, 上方 42cm）
```

对于 PiPlus：
```
camera_pos ≈ pelvis_pos + [0.05, 0, 0.25]  （前向 5cm, 上方 25cm）
```

**始终存在一个固定偏移**，即使头部正视前方也是如此。

#### 对于其他机器人的解算（world_parser.py:114-140）

```python
elif obj_type == "P":
    team = seen_object.get('team')
    player_id = seen_object.get('id')

    # 取可见身体部位的极坐标
    objects = [seen_object.get('head'), seen_object.get('l_foot'),
               seen_object.get('r_foot')]
    seen_objects = [obj for obj in objects if obj]

    if seen_objects:
        # 每个部位转笛卡尔
        local_cartesian = [MathOps.deg_sph2cart(obj) for obj in seen_objects]
        # 取平均作为近似位置
        approximated_centroid = np.mean(local_cartesian, axis=0)
        # 变换到全局坐标
        player.position = MathOps.rel_to_global_3d(
            local_pos_3d=approximated_centroid,
            global_pos_3d=world.global_position,
            global_orientation_quat=robot._global_cheat_orientation
        )
```

**注意**：这里用的 key 是 `head`、`l_foot`、`r_foot`，但 T1 server 发的 vismarker 名称实际是 `head-vismarker`、`lfoot-vismarker`、`rfoot-vismarker`（无下划线，且 `-vismarker` 后缀已被 server 剥离后变为 `head`、`lfoot`、`rfoot`），而 client 代码里写的是 `head`、`l_foot`、`r_foot`。`head` 匹配，但 `l_foot`/`r_foot` **不匹配** `lfoot`/`rfoot`（少了下划线），这是一个潜在 bug。

#### 对于地标的解算（world_parser.py:142-148）

```python
elif obj_type:
    polar_coords = np.array(seen_object['pol'])
    world.field.field_landmarks.update_from_perception(
        landmark_id=obj_type,
        landmark_pos=polar_coords
    )
```

`field_landmarks.py` 中同样使用 `deg_sph2cart` + `rel_to_global_3d` 进行相同的变换。

---

## 4. 完整数据流数值示例

假设 T1 机器人在世界坐标 (0, 0, 0.67) 处正视前方（头部零位），球在世界坐标 (3.0, -1.0, 0.11)。

### Server 端计算

```
camera_pos ≈ [0.1125, 0, 1.10]  （经过头部运动链计算）
camera_rot ≈ I (单位矩阵，头部正视前方)

local = I^T * ([3.0, -1.0, 0.11] - [0.1125, 0, 1.10])
      = [2.8875, -1.0, -0.99]

distance  = sqrt(2.8875² + 1.0² + 0.99²) ≈ 3.24
azimuth   = atan2(-1.0, 2.8875) * 180/π ≈ -19.10°
elevation = asin(-0.99 / 3.24) * 180/π   ≈ -17.79°

发送: (B (pol 3.24 -19.10 -17.79))
```

### Client 端计算

```
极坐标输入: [3.24, -19.10, -17.79]

Step ⑧: deg_sph2cart
  r = 3.24, h = -19.10° = -0.3334 rad, v = -17.79° = -0.3105 rad
  x = 3.24 * cos(-0.3105) * cos(-0.3334) = 3.24 * 0.9523 * 0.9448 ≈ 2.917
  y = 3.24 * cos(-0.3105) * sin(-0.3334) = 3.24 * 0.9523 * (-0.3273) ≈ -1.010
  z = 3.24 * sin(-0.3105) = 3.24 * (-0.3056) ≈ -0.990
  local_cartesian = [2.917, -1.010, -0.990]

Step ⑨: rel_to_global_3d
  rotation ≈ I (头部正前方, torso 四元数约为单位)
  global_pos = [0, 0, 0.67] + I * [2.917, -1.010, -0.990]
             = [2.917, -1.010, -0.320]

真实球位: [3.0, -1.0, 0.11]
计算结果: [2.917, -1.010, -0.320]
误差:     [-0.083, -0.010, -0.430]
```

**误差来源**：
- X 方向 -0.083m：相机前向偏移 0.1125m 未补偿
- Z 方向 -0.430m：相机高度 1.10m vs Pelvis 高度 0.67m，差 0.43m 未补偿
- Y 方向基本准确

---

## 5. 误差对实际策略的影响

| 场景 | 误差量级 | 影响 |
|------|----------|------|
| T1 头部正视前方 | 方向误差≈0，位置误差≈固定偏移 [~0.11, 0, ~0.42] m | 水平面影响小，高度偏差大 |
| T1 头部偏转 yaw=30° | 方向误差中等（旋转偏差 30°） | 球在侧面时全局位置计算明显偏 |
| PiPlus | 方向误差≈0，位置误差≈固定偏移 [~0.05, 0, ~0.25] m | 比 T1 小（相机更近躯干） |
| 只用 2D 距离 `ball_pos[:2]` | 水平误差较小 | `decision_maker.py` 只用 2D，影响有限 |

**当前代码的实际使用**：`decision_maker.py:106` 只用 `ball_pos[:2]` 和 `global_position[:2]`，Z 方向的大误差不影响决策，但如果未来需要精确 3D 球位（如踢球力量控制），需修正。
