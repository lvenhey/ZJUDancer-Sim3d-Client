# 3v3 T1 机器人策略部署细节指南

本文档详细说明 dancer-mujocosim 客户端框架中 T1 机器人的架构实现，以及如何为不同球员部署差异化策略、配合，以及如何集成自己的步态框架。

---

## 1. 框架整体架构

### 1.1 组件层次图

```
run_player.py
    │
    └── Agent (mujococodebase/agent.py)
          │
          ├── World (mujococodebase/world/world.py)
          │     ├── Field (HL Adult 14x9m / FIFA 105x68m)
          │     ├── PlayMode / PlayModeGroup
          │     ├── ball_pos [x, y, z]
          │     ├── global_position [x, y, z]
          │     └── other_robots []
          │
          ├── Robot (mujococodebase/robot.py)
          │     ├── T1 (23 DOF)
          │     │     └── ROBOT_MOTORS[23]
          │     └── PiPlus (20 DOF)
          │           └── ROBOT_MOTORS[20]
          │
          ├── SkillsManager (mujococodebase/skills/skills_manager.py)
          │     ├── Walk         → walk.onnx (T1 步态神经网络)
          │     ├── WalkPiPlus   → pi_plus_amp_1201_policy_1.onnx
          │     ├── Neutral      → neutral.yaml (中性站立姿态)
          │     └── GetUp        → get_up_front/back.yaml (起身)
          │
          ├── DecisionMaker (mujococodebase/decision_maker.py)
          │     └── update_current_behavior() ← 每仿真步调用一次
          │
          ├── Server (mujococodebase/server.py)
          │     └── TCP socket ↔ RCSSServerMJ
          │
          └── WorldParser (mujococodebase/world_parser.py)
                └── 解析 S-expression 感知消息
```

### 1.2 每个仿真步的执行流

```python
# agent.py: Agent.run() 主循环
while True:
    self.server.receive()                          # 1. 接收感知
    self.world.update()                            # 2. 更新世界状态
    self.decision_maker.update_current_behavior()  # 3. 决策 + 执行技能
    self.server.send()                             # 4. 发送动作
```

---

## 2. 技能系统（Skills）详解

### 2.1 Skill 基类接口

所有技能继承自 `mujococodebase/skills/skill.py` 中的 `Skill` 抽象类：

```python
class Skill(ABC):
    def execute(self, reset: bool, *args, **kwargs) -> bool:
        """
        执行技能一步。
        reset=True 表示这是该技能本次被选中后的第一次调用（可用于初始化内部状态）。
        返回 True 表示技能已完成，False 表示仍在执行中。
        """
        ...

    def is_ready(self, *args, **kwargs) -> bool:
        """
        检查当前条件是否满足该技能的触发条件。
        例如 GetUp 技能在机器人倒地时返回 True。
        """
        ...
```

### 2.2 Walk 技能（ONNX 神经网络步态）

**文件：** `mujococodebase/skills/walk/walk.py` + `walk.onnx`

这是最核心的运动技能，使用训练好的强化学习步态策略网络。

**调用方式：**

```python
skills_manager.execute(
    "Walk",
    target_2d=np.array([x, y]),  # 目标位置（绝对坐标）或相对速度
    is_target_absolute=True,      # True=绝对坐标，False=相对速度
    orientation=angle_deg,        # 目标朝向（度），None 表示自动对准目标
    is_orientation_absolute=True  # True=全局坐标系，False=相对偏转
)
```

**观测向量构建（69 维）：**

```
[0:23]   关节位置（弧度，标准化后，乘以 train_sim_flip）
[23:46]  关节速度（弧度/秒，除以 110.0，乘以 train_sim_flip）
[46:66]  上一帧动作（20 维，除以 10.0）
[66:69]  陀螺仪角速度（弧度/秒，除以 50.0，clip 至 ±1.0）
[69:72]  速度指令 [vx, vy, wz]（clip：vx ±0.5, vy ±0.25, wz ±0.25）
[72:75]  重力投影（通过四元数旋转 [0,0,-1] 到机体坐标系）
整体 clip 至 [-10.0, 10.0]
```

**输出处理：**

```python
# nn_action: 20 维（T1 的腿部+腰部关节）
target = joint_nominal_position + 0.5 * nn_action  # scaling_factor = 0.5
target *= train_sim_flip                             # 坐标系对齐
# 转为度数后发送：target * 180/π
# PD 增益：kp=25, kd=0.6
```

### 2.3 GetUp 技能（倒地起身状态机）

**文件：** `mujococodebase/skills/keyframe/get_up/get_up.py`

```
触发条件：陀螺仪任意轴角速度 > 阈值（默认 2.5 rad/s → is_ready() 返回 True）

执行阶段：
  Phase 0: Neutral - 等待身体稳定（陀螺仪 < 2.5 且累计 3 帧以上）
  Phase 1: 检测倒向 - acc[0] < -8 m/s² → 前倒；acc[0] > 8 → 后倒
  Phase 2: 执行起身关键帧序列（前倒 get_up_front.yaml / 后倒 get_up_back.yaml）
  Phase 3: Walk(target=(0,0)) 稳定行走约 1.5 秒
```

**触发逻辑（在 DecisionMaker 中）：**

```python
# 最高优先级：倒地立即接管
if self.is_getting_up or self.agent.skills_manager.is_ready(skill_name="GetUp"):
    self.is_getting_up = not self.agent.skills_manager.execute(skill_name="GetUp")
```

### 2.4 Neutral 技能（中性站立姿态）

**文件：** `mujococodebase/skills/keyframe/poses/neutral/neutral.py` + `neutral.yaml`

单帧 YAML 关键帧，机器人保持对称站立姿态。用于：
- 开球前等待
- 进球/被进球后重置
- GetUp 稳定阶段

**YAML 关键帧格式：**

```yaml
# neutral.yaml 示例格式
- duration: 1          # 持续帧数
  joints:
    HeadYaw: 0.0
    HeadPitch: 0.0
    LShoulderPitch: 80.0
    # ... 所有关节目标角度（度）
  kp: 150
  kd: 1
```

---

## 3. 当前决策逻辑（DecisionMaker）详解

### 3.1 完整决策流程

```python
# mujococodebase/decision_maker.py
def update_current_behavior(self):
    # 0. 游戏结束：什么都不做
    if playmode is GAME_OVER:
        return

    # 1. BEAM 阶段：传送到初始位置
    if playmode_group in (ACTIVE_BEAM, PASSIVE_BEAM):
        server.commit_beam(pos=BEAM_POSES[field][player_number])

    # 2. 最高优先级：倒地起身
    if is_getting_up or GetUp.is_ready():
        is_getting_up = not skills_manager.execute("GetUp")

    # 3. 正常比赛 / 我方开球 / 对方开球 → 带球进攻
    elif playmode is PLAY_ON:
        carry_ball()

    # 4. 特殊状态（进球/开球前）→ 站立等待
    elif playmode in (BEFORE_KICK_OFF, THEIR_GOAL, OUR_GOAL):
        skills_manager.execute("Neutral")

    # 5. 其他所有模式 → 带球进攻
    else:
        carry_ball()

    # 最后：提交所有关节 PD 命令
    robot.commit_motor_targets_pd()
```

### 3.2 carry_ball 带球行为逻辑

```python
def carry_ball(self):
    their_goal = world.field.get_their_goal_position()[:2]  # 对方球门位置
    ball = world.ball_pos[:2]
    my_pos = world.global_position[:2]

    # 球→球门方向
    ball_to_goal_dir = normalize(their_goal - ball)

    # 目标站位：球后方 0.30m（对准球和球门的连线）
    carry_pos = ball - ball_to_goal_dir * 0.30

    # 判断是否对齐（机器人→球的方向与球→球门方向夹角 < 7.5°）
    aligned = angle_between(my_to_ball_dir, ball_to_goal_dir) <= 7.5°

    # 判断是否在球后方
    behind_ball = dot(my_pos - ball, ball_to_goal_dir) < 0

    if not aligned or not behind_ball:
        # 先走到球后方的准备位置
        Walk(target=carry_pos, orientation=desired_orientation)
    else:
        # 已对准，推球向球门走
        Walk(target=their_goal, orientation=desired_orientation)
```

---

## 4. 3v3 多角色策略实现方法

以下是在现有框架中实现差异化策略的具体方法。

### 4.1 角色分配设计

HL Adult 3v3 比赛中，3 个球员使用编号 1、2、3，建议如下分配：

| 球员编号 | 角色 | 初始位置（现有 BEAM_POSES） |
|---------|------|--------------------------|
| 1 | 守门员（Goalkeeper） | (7.0, 0.0, 0) — 靠近己方球门 |
| 2 | 中场（Midfielder） | (2.0, -1.5, 0) |
| 3 | 前锋（Striker） | (2.0, 1.5, 0) |

### 4.2 在 DecisionMaker 中实现角色分配

修改 `mujococodebase/decision_maker.py`，在 `update_current_behavior()` 中根据球员编号调用不同行为：

```python
def update_current_behavior(self) -> None:
    if self.agent.world.playmode is PlayModeEnum.GAME_OVER:
        return

    # BEAM 阶段
    if self.agent.world.playmode_group in (
        PlayModeGroupEnum.ACTIVE_BEAM,
        PlayModeGroupEnum.PASSIVE_BEAM,
    ):
        self.agent.server.commit_beam(
            pos2d=self.BEAM_POSES[type(self.agent.world.field)][self.agent.world.number][:2],
            rotation=self.BEAM_POSES[type(self.agent.world.field)][self.agent.world.number][2],
        )

    # 最高优先级：倒地起身
    if self.is_getting_up or self.agent.skills_manager.is_ready(skill_name="GetUp"):
        self.is_getting_up = not self.agent.skills_manager.execute(skill_name="GetUp")
        self.agent.robot.commit_motor_targets_pd()
        return

    # 根据角色分配不同行为
    number = self.agent.world.number
    if number == 1:
        self.goalkeeper_behavior()
    elif number == 2:
        self.midfielder_behavior()
    elif number == 3:
        self.striker_behavior()

    self.agent.robot.commit_motor_targets_pd()
```

### 4.3 前锋策略（Striker）

```python
def striker_behavior(self):
    """
    前锋：直接带球进攻，优先级：射门 > 带球推进
    """
    playmode = self.agent.world.playmode

    if playmode in (PlayModeEnum.BEFORE_KICK_OFF, PlayModeEnum.OUR_GOAL, PlayModeEnum.THEIR_GOAL):
        self.agent.skills_manager.execute("Neutral")
        return

    # 始终进攻，尝试带球到对方球门
    self.carry_ball()
```

### 4.4 中场策略（Midfielder）

```python
def midfielder_behavior(self):
    """
    中场：若前锋已在球附近则支援，否则保持中场位置
    """
    playmode = self.agent.world.playmode

    if playmode in (PlayModeEnum.BEFORE_KICK_OFF, PlayModeEnum.OUR_GOAL, PlayModeEnum.THEIR_GOAL):
        self.agent.skills_manager.execute("Neutral")
        return

    ball_pos = self.agent.world.ball_pos[:2]
    my_pos = self.agent.world.global_position[:2]
    field = self.agent.world.field

    # 中场支援位置：在球和己方球门之间，保持距离
    our_goal = field.get_our_goal_position()[:2]
    mid_support_pos = ball_pos * 0.4 + our_goal * 0.6  # 偏向己方球门一侧

    dist_to_ball = np.linalg.norm(ball_pos - my_pos)

    # 如果球在己方半场或自己是离球最近的，则去带球
    if ball_pos[0] < 0 or dist_to_ball < 1.5:
        self.carry_ball()
    else:
        # 否则走到支援位置，朝向对方球门
        their_goal = field.get_their_goal_position()[:2]
        desired_orientation = MathOps.vector_angle(their_goal - my_pos)
        self.agent.skills_manager.execute(
            "Walk",
            target_2d=mid_support_pos,
            is_target_absolute=True,
            orientation=desired_orientation
        )
```

### 4.5 守门员策略（Goalkeeper）

```python
def goalkeeper_behavior(self):
    """
    守门员：守在球门线前，横向跟随球的位置
    """
    playmode = self.agent.world.playmode

    if playmode in (PlayModeEnum.BEFORE_KICK_OFF, PlayModeEnum.OUR_GOAL, PlayModeEnum.THEIR_GOAL):
        self.agent.skills_manager.execute("Neutral")
        return

    ball_pos = self.agent.world.ball_pos[:2]
    field = self.agent.world.field
    our_goal = field.get_our_goal_position()[:2]

    # 守门员站位：在球门线前 1m，横向跟随球
    gk_x = our_goal[0] + 1.0  # 球门前 1m
    gk_y = np.clip(ball_pos[1], -1.5, 1.5)  # 横向跟球但限制范围
    gk_pos = np.array([gk_x, gk_y])

    # 始终面向球
    their_goal = field.get_their_goal_position()[:2]
    face_direction = MathOps.vector_angle(ball_pos - field.get_our_goal_position()[:2])

    self.agent.skills_manager.execute(
        "Walk",
        target_2d=gk_pos,
        is_target_absolute=True,
        orientation=face_direction
    )
```

### 4.6 队伍协同：防止多人同时抢球

为避免所有球员都冲向同一个球，可以实现**距离仲裁**：只让离球最近的球员进攻，其他球员保持位置。

由于现有框架中每个 Agent 是独立进程，无法直接共享内存，需要通过**约定规则**来间接协同（无需真正通信）：

```python
def get_role_for_current_situation(self) -> str:
    """
    根据球的位置和自己的编号，动态决定当前角色。
    规则：离球最近的非守门员球员去带球，其余球员支援。

    由于无法直接通信，使用"确定性竞争"规则：
    编号较小的球员在距离相近时优先带球。
    """
    number = self.agent.world.number

    if number == 1:
        return "goalkeeper"

    ball_pos = self.agent.world.ball_pos[:2]
    my_pos = self.agent.world.global_position[:2]
    my_dist = np.linalg.norm(ball_pos - my_pos)

    # 如果球在己方半场（紧急情况），任何球员都可以抢球
    if ball_pos[0] < -3.0:
        return "attacker"

    # 球员 3 是主要进攻者，距离足够近时带球
    if number == 3 and my_dist < 3.0:
        return "attacker"

    # 球员 2 在球员 3 很远时也可以带球
    if number == 2 and my_dist < 2.0:
        return "attacker"

    return "support"
```

---

## 5. 部署自己的步态框架

### 5.1 替换 walk.onnx（最简单方式）

如果你有自己训练的 ONNX 步态策略，且**输入/输出格式与现有模型相同**（69维观测→20维动作），只需替换文件：

```bash
# 备份原有模型
cp mujococodebase/skills/walk/walk.onnx mujococodebase/skills/walk/walk.onnx.bak

# 替换为你的模型
cp /path/to/your_policy.onnx mujococodebase/skills/walk/walk.onnx
```

如果你的观测向量格式不同，需要修改 `walk.py` 中的 `execute()` 方法来重建观测向量。

### 5.2 添加新的 ONNX 步态技能

如果你的模型有不同的输入格式，创建新的 Skill 类：

**第一步：** 在 `mujococodebase/skills/walk/` 下创建新文件，例如 `my_walk.py`：

```python
import os
import numpy as np
from mujococodebase.skills.skill import Skill
from mujococodebase.utils.neural_network import run_network, load_network

class MyWalk(Skill):
    def __init__(self, agent):
        super().__init__(agent)
        # 加载你的模型
        self.model = load_network(
            model_path=os.path.join(os.path.dirname(__file__), "my_policy.onnx")
        )
        self.previous_action = np.zeros(20)  # 根据你的模型调整维度

    def execute(self, reset: bool, target_2d, is_target_absolute: bool,
                orientation=None, is_orientation_absolute=True) -> bool:
        robot = self.agent.robot
        world = self.agent.world

        if reset:
            self.previous_action = np.zeros(20)

        # ========= 构建你的观测向量 =========
        # 示例：使用简化的 30 维观测
        joint_pos = np.deg2rad(list(robot.motor_positions.values()))
        joint_vel = np.deg2rad(list(robot.motor_speeds.values()))
        gyro = np.deg2rad(robot.gyroscope) / 50.0
        # 计算速度指令（与原 walk.py 相同）
        ...
        observation = np.concatenate([joint_pos, joint_vel, gyro, velocity_cmd])
        observation = np.clip(observation, -10.0, 10.0)

        # ========= 运行神经网络 =========
        nn_action = run_network(obs=observation, model=self.model)

        # ========= 应用动作到关节 =========
        for idx, motor_name in enumerate(robot.ROBOT_MOTORS):
            target_deg = your_nominal[idx] + 0.5 * nn_action[idx]
            target_deg = target_deg * (180.0 / np.pi)
            robot.set_motor_target_position(motor_name, target_deg, kp=25, kd=0.6)

        self.previous_action = nn_action
        return False  # Walk 技能永不结束，返回 False

    def is_ready(self, *args, **kwargs) -> bool:
        return True
```

**第二步：** 在 `SkillsManager.create_skills()` 中注册新技能：

```python
# mujococodebase/skills/skills_manager.py
from mujococodebase.skills.walk.my_walk import MyWalk

def create_skills(self):
    classes = [MyWalk, Neutral, GetUp]  # 替换 Walk
    self.skills = {cls.__name__: cls(agent=self.agent) for cls in classes}
```

**第三步：** 在 `DecisionMaker` 中使用新技能名：

```python
self.agent.skills_manager.execute("MyWalk", target_2d=..., ...)
```

### 5.3 添加基于 YAML 关键帧的新动作

关键帧系统非常适合写固定动作（踢球、举手等）。

**第一步：** 创建关键帧 YAML 文件（参考 `get_up_front.yaml`）：

```yaml
# my_kick.yaml
- duration: 10          # 持续 10 帧
  joints:
    HeadYaw: 0.0
    LHipPitch: -30.0    # 左腿后摆
    LKneePitch: 60.0
    LAnklePitch: -30.0
    # ... 其他关节
  kp: 150
  kd: 1

- duration: 8           # 第二阶段：前摆踢球
  joints:
    LHipPitch: 40.0
    LKneePitch: 10.0
    # ...
  kp: 200
  kd: 2
```

**第二步：** 创建对应的 Skill 类（参考 `get_up.py`）：

```python
# mujococodebase/skills/keyframe/kick/kick.py
import os
from mujococodebase.skills.keyframe.keyframe import KeyframeSkill

class Kick(KeyframeSkill):
    def __init__(self, agent):
        super().__init__(
            agent=agent,
            yaml_path=os.path.join(os.path.dirname(__file__), "my_kick.yaml")
        )

    def is_ready(self, *args, **kwargs) -> bool:
        # 定义何时可以触发踢球（例如：球在脚前方 0.2-0.4m）
        ball = self.agent.world.ball_pos[:2]
        my_pos = self.agent.world.global_position[:2]
        dist = np.linalg.norm(ball - my_pos)
        return 0.2 <= dist <= 0.4
```

**第三步：** 注册并在决策中使用：

```python
# skills_manager.py 中添加
from mujococodebase.skills.keyframe.kick.kick import Kick
classes = [Walk, Neutral, GetUp, Kick]

# decision_maker.py 中使用
if self.agent.skills_manager.is_ready("Kick"):
    finished = self.agent.skills_manager.execute("Kick")
```

### 5.4 集成外部步态控制器（如 WBC、基于模型的控制器）

如果你有 Python 接口的外部控制器（例如 WBC 全身控制），可以将其封装为 Skill：

```python
class ExternalControllerWalk(Skill):
    def __init__(self, agent):
        super().__init__(agent)
        # 初始化你的外部控制器
        from your_controller import WBC
        self.controller = WBC(robot_config="T1")

    def execute(self, reset: bool, target_2d, is_target_absolute: bool,
                orientation=None, **kwargs) -> bool:
        robot = self.agent.robot
        world = self.agent.world

        if reset:
            self.controller.reset()

        # 构建控制器输入
        state = {
            "joint_pos": list(robot.motor_positions.values()),  # 度
            "joint_vel": list(robot.motor_speeds.values()),      # 度/秒
            "orientation": robot._global_cheat_orientation,      # 四元数 [x,y,z,w]
            "gyro": robot.gyroscope,                             # 度/秒
            "acc": robot.accelerometer,                          # m/s²
            "position": list(world.global_position),             # 米
        }

        # 计算目标速度指令
        cmd_vel = self._compute_velocity_command(target_2d, orientation)
        state["cmd_vel"] = cmd_vel

        # 控制器计算目标关节角
        target_joints = self.controller.compute(state)  # 返回字典或列表

        # 设置关节目标
        for idx, motor_name in enumerate(robot.ROBOT_MOTORS):
            robot.set_motor_target_position(
                motor_name,
                target_joints[idx],  # 度数
                kp=your_kp,
                kd=your_kd
            )

        return False

    def is_ready(self, *args, **kwargs) -> bool:
        return True
```

### 5.5 可用的机器人状态信息

在任何技能中，通过 `self.agent` 可以访问以下信息：

```python
robot = self.agent.robot
world = self.agent.world

# 关节状态（所有值均为度 / 度每秒）
robot.motor_positions        # dict: {motor_name: position_deg}
robot.motor_speeds           # dict: {motor_name: speed_deg_per_s}

# IMU 传感器
robot.gyroscope              # [roll_rate, pitch_rate, yaw_rate] 度/秒
robot.accelerometer          # [ax, ay, az] m/s²（含重力）

# 姿态（全局）
robot._global_cheat_orientation  # 四元数 [x, y, z, w]（服务器直接提供）
robot.global_orientation_euler   # 欧拉角 [roll, pitch, yaw] 度

# 世界状态
world.global_position        # [x, y, z] 米（全局坐标）
world.ball_pos               # [x, y, z] 米（球的全局坐标）
world.number                 # 球员编号（int）
world.team_name              # 队伍名称（str）
world.playmode               # PlayModeEnum
world.playmode_group         # PlayModeGroupEnum
world.field                  # HLAdultField 或 FIFAField
world.field.get_their_goal_position()  # 对方球门位置 [x, y, z]
world.field.get_our_goal_position()    # 己方球门位置 [x, y, z]
```

### 5.6 设置关节目标接口

```python
robot.set_motor_target_position(
    motor_name: str,   # 关节名称，例如 "LKneePitch"
    target_deg: float, # 目标角度（度）
    kp: float,         # 比例增益（推荐 Walk: 25, 固定姿态: 150）
    kd: float          # 微分增益（推荐 Walk: 0.6, 固定姿态: 1.0）
)

# 所有关节设置完毕后，调用此方法发送
robot.commit_motor_targets_pd()
```

---

## 6. 关键文件路径速查

| 需要修改的功能 | 对应文件 |
|--------------|---------|
| 球员角色分配 / 决策逻辑 | `mujococodebase/decision_maker.py` |
| 添加新技能 | `mujococodebase/skills/` 下新建子目录 |
| 注册技能 | `mujococodebase/skills/skills_manager.py` |
| 步态模型 (T1) | `mujococodebase/skills/walk/walk.onnx` |
| 步态参数/观测 (T1) | `mujococodebase/skills/walk/walk.py` |
| 步态模型 (PiPlus) | `mujococodebase/skills/walk/walk_piplus.py` |
| 起身关键帧 (前倒) | `mujococodebase/skills/keyframe/get_up/get_up_front.yaml` |
| 起身关键帧 (后倒) | `mujococodebase/skills/keyframe/get_up/get_up_back.yaml` |
| 中性站立姿态 | `mujococodebase/skills/keyframe/poses/neutral/neutral.yaml` |
| 初始 BEAM 位置 | `mujococodebase/decision_maker.py` `BEAM_POSES` 字典 |
| 场地/坐标工具 | `mujococodebase/utils/math_ops.py` |
| 世界状态 | `mujococodebase/world/world.py` |

---

## 7. 调试与测试建议

### 7.1 单 Agent 调试

```bash
# 只启动 1 个 agent，用于调试单个球员行为
python run_player.py -n 1 -t TestTeam -f hl_adult -r T1
```

添加日志：

```python
import logging
logger = logging.getLogger(__name__)

# 在 DecisionMaker 中
logger.info(f"Player {self.agent.world.number}: playmode={self.agent.world.playmode}, ball={self.agent.world.ball_pos[:2]}")
```

### 7.2 快速功能验证

```bash
# 测试 walk 步态
python simple_walk_test.py

# T1 步态专项测试
python t1_walk_test.py

# 快速开球测试
python quick_kickoff.py
```

### 7.3 策略验证流程

1. 启动 Server（带可视化）：`rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025`
2. 启动单队测试：`bash start3v3.sh`
3. 观察 MuJoCo Viewer 中 3 个球员的行为是否符合预期
4. 若需要两队对战，使用 `start3v3_team1.sh` + `start3v3_team2.sh`

### 7.4 ONNX 模型检查

```bash
# 检查模型输入输出维度
python inspect_onnx.py  # 在 RCSSServerMJ 目录下
```

或在 Python 中：

```python
import onnxruntime as ort
sess = ort.InferenceSession("walk.onnx")
print("输入:", [(i.name, i.shape) for i in sess.get_inputs()])
print("输出:", [(o.name, o.shape) for o in sess.get_outputs()])
```
