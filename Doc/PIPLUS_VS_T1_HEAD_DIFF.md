# PiPlus 因缺少头部关节导致的与 T1 行为差异全面分析

---

## 一、物理结构差异

### T1 头部运动链（有 2 个头部关节 + 独立相机）

```
torso (freejoint, 初始高度 0.6735m)
 └── H1 body  (pos="0.0625 0 0.243" 相对 torso)
      joint: AAHead_yaw  (绕 Z 轴, ±90°, actuator: he1)
      └── H2 body  (pos="0 0 0.06185" 相对 H1)
           joint: Head_pitch  (绕 Y 轴, -20°~70°, actuator: he2)
           site: camera       (pos="0.05 0 0.12" 相对 H2)
           site: head-vismarker (pos="0.01 0 0.11" 相对 H2)
```

**T1 相机在世界坐标系中的默认高度**：0.6735 + 0.243 + 0.06185 + 0.12 ≈ **1.10 m**

### PiPlus 头部结构（无头部关节，相机固定在躯干上）

```
torso (freejoint, 初始高度 0.39m)
 site: camera  (pos="0.05 0 0.25" 相对 torso)
 site: imu     (pos="0 0 0" 相对 torso)
 （无头部 body，无头部 joint，无 vismarker）
```

**PiPlus 相机在世界坐标系中的默认高度**：0.39 + 0.25 = **0.64 m**

---

## 二、行为差异逐项分析

### 差异 1：视野控制能力

| 维度 | T1 | PiPlus |
|------|-----|--------|
| 相机自由度 | 2 DOF（yaw ±90°, pitch -20°~70°） | 0 DOF（固定） |
| 不转身可观察范围 | 水平最大 ±150°（head yaw ±90° + FOV ±60°） | 仅 ±60°（FOV 本身） |
| 垂直观察能力 | 可向下看 80°（pitch -20° + FOV 60°）或向上看 130° | 仅 ±60° |
| 追球策略 | 可通过转头保持球在视野内，身体不动 | **必须整体转身**才能看到侧方/后方的球 |

**实际影响**：
- PiPlus 丢球概率更高：球从侧面飞过时，PiPlus 无法通过转头追踪
- PiPlus 定位更慢：看地标需要转身，影响行走效率
- PiPlus 不能边走边看侧面的队友/对手

### 差异 2：对其他机器人的可见性（vismarker）

| | T1 | PiPlus |
|--|-----|--------|
| **vismarker sites** | `head-vismarker`, `lfoot-vismarker`, `rfoot-vismarker` | **无** |
| **被其他 agent See 到** | 会出现 `(P (team ...) (id ...) (head-vismarker ...) ...)` | **完全不会出现** |

**源码证据**（`sim_agent.py:71`）：
```python
self._markers = [(site.name, site.name[prefix_len:-10])
                  for site in self.spec.sites if site.name.endswith('-vismarker')]
```

PiPlus 的 `robot.xml` 中没有任何以 `-vismarker` 结尾的 site，因此 `player.markers` 为空列表。

在 `simulation.py:436-439`：
```python
n_player_markers = len(player.markers)  # PiPlus: 0
player_detections = [...]  # 空列表
if player_detections:  # False，不会添加
    obj_detections.append(AgentDetection(...))
```

**实际影响**：
- 其他 agent（无论 T1 还是 PiPlus）的 See 消息中**永远不会包含 PiPlus 机器人**
- 无法通过视觉感知发现 PiPlus 队友或对手的位置
- 多智能体协作（如传球）中，看不到 PiPlus 队友
- 对抗中，看不到 PiPlus 对手，无法进行防守决策

### 差异 3：Walk NN 的 DOF 差异

| | T1 Walk | PiPlus WalkPiPlus |
|--|---------|-------------------|
| NN 模型 | `walk.onnx` | `pi_plus_amp_1201_policy_1.onnx` |
| 控制关节数 | **23**（含 he1, he2 头部） | **20**（无头、无腕） |
| 头部是否被 NN 控制 | 是，NN 输出的前 2 维控制头部 | 不适用 |
| 帧堆叠 | 无 | 5 帧堆叠（345 维输入） |
| 动作缩放 | 0.5 | 0.25 |
| PD 增益 | 统一 kp=25, kd=0.6 | 每关节独立（腿 kp=60-80, 臂 kp=30） |
| 观测空间 | ~78 维（23×3 + 9） | 69 维 × 5 帧 = 345 维 |
| 关节索引重映射 | 无 | 有（`mujoco_to_isaac_idx`，因训练用 Isaac Gym） |

**T1 Walk 的 ROBOT_MOTORS 顺序**（`robot.py:133-157`）：
```
he1, he2, lae1, lae2, lae3, lae4, rae1, rae2, rae3, rae4, te1,
lle1, lle2, lle3, lle4, lle5, lle6, rle1, rle2, rle3, rle4, rle5, rle6
```
前两个 `he1`（Head_yaw）和 `he2`（Head_pitch）就是头部关节。Walk NN 的输出前两维直接控制头部。

**PiPlus 的 ROBOT_MOTORS 顺序**（`robot.py:293-317`）：
```
l_hip_pitch_joint, l_hip_roll_joint, l_thigh_joint, l_calf_joint,
l_ankle_pitch_joint, l_ankle_roll_joint,
l_shoulder_pitch_joint, l_shoulder_roll_joint, l_upper_arm_joint, l_elbow_joint,
r_hip_pitch_joint, ... (对称右侧)
```
完全没有头部和腰部关节。

### 差异 4：IMU / 作弊传感器命名

| | T1 | PiPlus |
|--|-----|--------|
| 四元数传感器 | `<framequat name="torso_quat" objname="torso"/>` | `<framequat name='orientation' objname='imu'/>` |
| 位置传感器 | `<framepos name="torso_pos" objname="torso"/>` | `<framepos name='position' objname='imu'/>` |
| 陀螺仪 | `<gyro name="torso_gyro" site="torso"/>` | `<gyro name='angular-velocity' site='imu'/>` |
| 加速度计 | `<accelerometer name="torso_acc" site="torso"/>` | `<accelerometer name='linear-acceleration' site='imu'/>` |

**实际影响**：Server 发给 client 的感知消息中传感器名字不同：
- T1：`(quat (n torso_quat) ...)`, `(pos (n torso_pos) ...)`
- PiPlus：`(quat (n orientation) ...)`, `(pos (n position) ...)`

Client 的 `world_parser.py` 用的是通用标签 `quat`/`pos` 来匹配，不依赖传感器名字，所以这一差异**不影响 client 解析**。

### 差异 5：腰部关节

| | T1 | PiPlus |
|--|-----|--------|
| 腰部关节 | `Waist`（绕 Z 轴，±90°，actuator: `te1`） | **无** |

T1 有独立的腰部旋转关节，可以上半身和下半身分别朝不同方向。PiPlus 躯干是一体的。

### 差异 6：摔倒检测阈值

`world.py:57-59`：
```python
def is_fallen(self) -> bool:
    threshold = 0.10 if self.agent.robot.name == "PiPlus" else 0.3
    return self.global_position[2] < threshold
```

PiPlus 体型较小（默认高度 0.39m vs T1 的 0.6735m），所以摔倒阈值不同：
- T1：高度 < 0.3m 判定为摔倒
- PiPlus：高度 < 0.10m 判定为摔倒

### 差异 7：PiPlus 额外有但 T1 没有的传感器

PiPlus 的 `robot.xml` 中还定义了 T1 没有的传感器：
- `actuatorfrc`：每个关节的力矩传感器（共 20 个）
- `velocimeter`（`linear-velocity`）：线速度传感器
- `magnetometer`：磁力计

但当前 server（`simulation.py`）**没有处理这些传感器类型**，所以它们在实际通信中不被使用。

---

## 三、对策略/决策的综合影响

| 能力维度 | T1 | PiPlus | 对策略影响 |
|----------|-----|--------|-----------|
| 视野搜索 | 可转头搜索球 | 必须转身搜索球 | PiPlus 搜索球慢、容易打断行走 |
| 被感知 | 可被其他 agent 看到 | 不可被看到 | PiPlus 多人协作通信困难 |
| 定位 | 可转头看地标辅助自定位 | 需要转身 | PiPlus 自定位精度可能更低 |
| 行走灵活性 | 有腰部关节帮助转向 | 无腰部，全靠腿部 | PiPlus 转弯能力可能受限 |
| NN 控制 | 23 DOF（含头部视觉搜索） | 20 DOF（纯运动） | 逻辑更简单但功能更少 |
