# ZJUDancer Sim 比赛全流程启动使用说明

本文档详细说明如何启动 Server 和 Client、整个比赛的交互流程、通信协议细节，以及常见问题处理。

---

## 1. 系统架构概览

```
┌─────────────────────────────────────────────────────────────────┐
│                        比赛系统架构                               │
│                                                                   │
│  ┌──────────────┐    TCP 60000    ┌────────────────────────────┐ │
│  │   Team A     │◄──────────────►│                            │ │
│  │  (3 agents)  │                │   RCSSServerMJ (Server)    │ │
│  └──────────────┘                │                            │ │
│                                  │   MuJoCo 物理仿真引擎        │ │
│  ┌──────────────┐    TCP 60000   │   - 场地 (HL Adult 14x9m)  │ │
│  │   Team B     │◄──────────────►│   - 球和机器人物理模型       │ │
│  │  (3 agents)  │                │   - 裁判逻辑                │ │
│  └──────────────┘                │                            │ │
│                                  │          TCP 60001         │ │
│  ┌──────────────┐                │   (Monitor 端口)           │ │
│  │   Monitor    │◄──────────────►│                            │ │
│  │ (可视化观看)  │                └────────────────────────────┘ │
│  └──────────────┘                                                 │
└─────────────────────────────────────────────────────────────────┘
```

**关键说明：**
- Server 同时监听两个端口：`60000`（Agent 连接）和 `60001`（Monitor 连接）
- 每个 Agent 都独立通过 TCP 连接到 Server
- Server 驱动仿真循环，每步向所有 Agent 广播感知数据，再收集所有 Agent 的动作
- MuJoCo 内置 Viewer 是 Server 的一部分，会随 Server 自动弹出

---

## 2. 启动 Server

### 2.1 基础启动命令

```bash
conda activate zjudancer
cd /home/eric/Desktop/zjudancer/Sim/RCSSServerMJ

# 标准 3v3 HL Adult 比赛启动
rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025
```

或使用提供的脚本（会自动先 pkill 旧进程）：

```bash
bash restart_server.sh
```

### 2.2 全部参数说明

| 参数 | 全名 | 默认值 | 说明 |
|------|------|--------|------|
| `-a` | `--host` | `127.0.0.1` | Server 绑定 IP 地址 |
| `-c` | `--aport` | `60000` | Agent 连接端口 |
| `-m` | `--mport` | `60001` | Monitor 连接端口 |
| `-f` | `--field` | — | 场地规格（见下表） |
| `-b` | `--rules` | — | 规则集（见下表） |
| `-S` | `--sequential` | False | 顺序模式（按顺序处理每个 agent） |
| `-s` | `--sync` | False | 同步模式（等所有 agent 都发送动作后再推进仿真） |
| `-r` | `--realtime` | True | 实时模式（仿真与真实时间同步） |
| `-v` | `--render` | True | 是否打开内置 MuJoCo Viewer |

**场地参数 `-f` 可选值：**

| 值 | 说明 |
|----|------|
| `hl_adult_2020` | HL Adult 14m × 9m 场地（3v3 比赛标准） |
| `hl_adult_2025` | HL Adult 2025 规格场地 |
| `fifa_2020` | FIFA 标准 105m × 68m 场地（11v11） |

**规则集参数 `-b` 可选值：**

| 值 | 说明 |
|----|------|
| `hl_adult` | HL Adult 标准规则 |
| `hl_adult_2025` | HL Adult 2025 规则 |
| `FIFA` | FIFA 标准规则 |

### 2.3 常用启动场景

```bash
# 3v3 标准比赛（有 MuJoCo 可视化窗口）
rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025

# 3v3 无头模式（无可视化，适合服务器训练）
rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025 -v False

# 同步模式（仿真等所有 agent 就绪才推进，调试用）
rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025 -s

# 允许远程连接（修改为本机 IP 或 0.0.0.0）
rcssservermj -a 0.0.0.0 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025
```

---

## 3. 启动 Client（Agent）

### 3.1 启动单个 Agent

```bash
conda activate zjudancer
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim

python run_player.py -n 1 -t TeamA --host 127.0.0.1 --port 60000 -f hl_adult -r T1
```

**参数说明：**

| 参数 | 全名 | 默认值 | 说明 |
|------|------|--------|------|
| `-n` | `--number` | `1` | 球员编号（3v3 为 1-3，11v11 为 1-11） |
| `-t` | `--team` | `Default` | 队伍名称 |
| `--host` | — | `127.0.0.1` | Server IP |
| `--port` | — | `60000` | Server Agent 端口 |
| `-f` | `--field` | `fifa` | 场地类型（`hl_adult` 或 `fifa`） |
| `-r` | `--robot` | `T1` | 机器人类型（`T1` 或 `PiPlus`） |

### 3.2 启动完整 3v3 队伍

使用提供的脚本，在一个终端中启动完整队伍（3 个 agent 进程）：

```bash
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim

# 使用默认参数（localhost:60000）
bash start3v3.sh

# 指定 Server 地址
bash start3v3.sh 192.168.1.100 60000
```

`start3v3.sh` 内容等效于：

```bash
export OMP_NUM_THREADS=1
python3 run_player.py --host localhost --port 60000 -n 1 -t MujocoCodebase -f hl_adult &
python3 run_player.py --host localhost --port 60000 -n 2 -t MujocoCodebase -f hl_adult &
python3 run_player.py --host localhost --port 60000 -n 3 -t MujocoCodebase -f hl_adult &
```

### 3.3 两队对战

打开三个终端：

```bash
# 终端 1：启动 Server
conda activate zjudancer
rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025

# 终端 2：启动 Team A
conda activate zjudancer
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim
bash start3v3_team1.sh   # 或手动启动 3 个 -t TeamA 的进程

# 终端 3：启动 Team B
conda activate zjudancer
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim
bash start3v3_team2.sh   # 或手动启动 3 个 -t TeamB 的进程
```

**启动顺序非常重要：必须先启动 Server，再启动 Client。**

---

## 4. 完整比赛流程

### 4.1 ⚠️ 关键：比赛不会自动开始！

Server 的裁判逻辑**不会**在 Agent 连接后自动触发开球。必须由操作员在 **MuJoCo Viewer 窗口**中按键盘手动触发：

| 按键 | 效果 |
|------|------|
| **K** | Kick-Off Left（左队开球，即先连接的 Team A） |
| **J** | Kick-Off Right（右队开球，即后连接的 Team B） |
| **B** | Drop-Ball（球落在当前位置，直接进入 PlayOn） |
| **H** | 显示 / 隐藏操作帮助菜单 |
| **Tab** | 切换摄像机（俯视 / 跟随） |

> 如果以 `-v False` 启动 Server（无头模式），则没有 Viewer 窗口，**只能通过 Monitor 客户端发命令**（见下文 4.4 节）。

### 4.2 完整操作步骤（手把手）

```
步骤 1. 启动 Server
    终端 1 执行：
    rcssservermj -a 127.0.0.1 -c 60000 -m 60001 -f hl_adult_2020 -b hl_adult_2025
    → MuJoCo Viewer 窗口弹出，场地空场，PlayMode = BeforeKickOff

步骤 2. 启动 Team A（左队）
    终端 2 执行：
    bash start3v3_team1.sh      （或 bash start3v3.sh）
    → 3 个 agent 进程连接到 Server
    → Server 日志打印：Player TeamLeft #1 joined the game.
    → Viewer 中出现 3 个蓝色机器人（左队）
    → Agent 开始发送 beam 命令，机器人传送到各自初始位置

步骤 3. 启动 Team B（右队）
    终端 3 执行：
    bash start3v3_team2.sh      （或手动启动 -t TeamRight 的 3 个进程）
    → 3 个 agent 连接，Viewer 中出现 3 个红色机器人（右队）
    → 同样 beam 到初始位置

步骤 4. 确认双方已就位
    在 Viewer 顶部信息栏确认：
    - 比赛模式：PlayMode = BeforeKickOff
    - 双方队名已显示（说明 init 消息已被正确接收）
    - 6 个机器人已站立在各自 beam 位置

步骤 5. ★ 按键触发开球 ★
    点击 MuJoCo Viewer 窗口（确保窗口获得焦点）
    按 K 键 → Kick-Off Left（左队先开球）
    或
    按 J 键 → Kick-Off Right（右队先开球）

    → PlayMode 变为 KickOff_Left（或 Right）
    → 持有开球权的队伍 agent 开始向球走去（carry_ball 行为）
    → 当该队球员脚部碰到球 → PlayMode 自动切换为 PlayOn
    → 比赛正式开始！

步骤 6. 进球后（自动处理）
    → PlayMode 切换为 Goal_Left 或 Goal_Right
    → 所有 agent 重新发送 beam 命令，传送到初始位置
    → 等待约 3 秒（goal_pause_time）
    → 裁判自动触发对方的 Kick-Off（不需要再按键！）
    → 比赛继续

步骤 7. 比赛结束
    → 达到半场时长（HL Adult 规则：10 分钟）
    → PlayMode 切换为 GameOver
    → 所有 agent 停止行动
```

### 4.3 比赛生命周期

```
Server 启动
    │
    ▼
等待 Agent 连接（BeforeKickOff）
    │  - Agent 自动 BEAM 到初始位置（beam 命令每帧发送直到 kickoff）
    │  - 裁判停在此状态，不自动推进
    ▼
★ 操作员按 K 或 J 键 ★
    │
    ▼
KickOff_Left/Right（开球等待）
    │  - 开球队 agent 执行 carry_ball，走向球
    │  - 对方队 agent 也执行 carry_ball（但受规则约束不能先碰球）
    │  - 若超过 kick_off_time（15秒）无人碰球 → 自动进入 PlayOn
    ▼（开球方碰到球）
PlayOn（正常比赛）◄─────────────────────────────┐
    │                                             │
    ├── 球出边线 → ThrowIn（边线球）              │
    ├── 球出底线 → CornerKick / GoalKick          │
    ├── 进球 → Goal_Left/Right                   │
    │           │ 所有人 beam，等 3 秒            │
    │           └─ 裁判自动触发对方 KickOff ──────┘
    ├── 越位 → Offside                           │
    └── 犯规 → FreeKick / DirectFreeKick         │
                └─ 触球后 → PlayOn ──────────────┘
    ▼（达到 half_time = 10min）
GameOver（比赛结束）
```

### 4.4 无头模式下通过 Monitor 客户端发开球命令

当 Server 以 `-v False` 启动（无 Viewer 窗口），需要通过 TCP 连接 Monitor 端口（60001）发送 S-expression 命令。命令格式如下：

```bash
# 用 netcat / nc 直接发命令（消息格式：4字节长度前缀 + 内容）
# 更方便的方式：用 Python 脚本发命令

python3 - <<'EOF'
import socket, struct

def send_cmd(host, port, cmd):
    data = cmd.encode()
    msg = struct.pack('>I', len(data)) + data
    with socket.socket() as s:
        s.connect((host, port))
        s.sendall(msg)

send_cmd('127.0.0.1', 60001, '(kickOff Left)')   # 左队开球
# send_cmd('127.0.0.1', 60001, '(kickOff Right)') # 右队开球
# send_cmd('127.0.0.1', 60001, '(dropBall)')       # 落球
# send_cmd('127.0.0.1', 60001, '(kickOff)')         # 随机队开球
EOF
```

**Monitor 端口支持的完整命令列表：**

| 命令 | 格式 | 说明 |
|------|------|------|
| kickOff | `(kickOff Left)` / `(kickOff Right)` / `(kickOff)` | 触发开球（随机/左/右） |
| dropBall | `(dropBall)` | 落球，球在原地进入 PlayOn |
| ball | `(ball (pos 0 0 0))` | 将球传送到指定坐标 |
| agent | `(agent (unum 1) (team TeamLeft) (move 2 0 0 0))` | 将指定球员传送到指定位置 |

### 4.5 Agent 初始 Beam 位置（HL Adult 场地）

Agent 在 `BeforeKickOff` 状态下每帧自动发送 beam 命令，传送到以下预设位置：

```
HL Adult 场地（14m × 9m）坐标系：中心为原点，右为正X，上为正Y

左队（蓝色，进攻方向 +X）：
  Player 1（守门员）: (-7.0,  0.0) — 守门位置（己方球门前）
  Player 2:          (-2.0, -1.5) — 中场左
  Player 3:          (-2.0,  1.5) — 中场右

右队（红色，进攻方向 -X，坐标在 beam_agent 中自动翻转）：
  Player 1（守门员）: (+7.0,  0.0) — 对应右侧球门前
  Player 2:          (+2.0, -1.5)
  Player 3:          (+2.0,  1.5)

注：Server 端 beam_agent() 会根据队伍左右自动取绝对值并乘以符号，
    Agent 只需在 decision_maker.py 的 BEAM_POSES 中填写"从己方视角"的坐标。
```

### 4.6 游戏模式（PlayMode）完整列表

| 模式字符串（Server） | PlayModeEnum | 说明 |
|---------------------|-------------|------|
| `BeforeKickOff` | `BEFORE_KICK_OFF` | 比赛未开始，准备阶段 |
| `KickOff_Left` | `OUR/THEIR_KICK_OFF` | 左/右队开球 |
| `PlayOn` | `PLAY_ON` | 正常比赛进行中 |
| `KickIn_Left/Right` | `OUR/THEIR_THROW_IN` | 边线球 |
| `corner_kick_left/right` | `OUR/THEIR_CORNER_KICK` | 角球 |
| `goal_kick_left/right` | `OUR/THEIR_GOAL_KICK` | 球门球 |
| `offside_left/right` | `OUR/THEIR_OFFSIDE` | 越位 |
| `free_kick_left/right` | `OUR/THEIR_FREE_KICK` | 间接任意球 |
| `direct_free_kick_left/right` | `OUR/THEIR_DIRECT_FREE_KICK` | 直接任意球 |
| `penalty_kick_left/right` | `OUR/THEIR_PENALTY_KICK` | 点球 |
| `penalty_shoot_left/right` | `OUR/THEIR_PENALTY_SHOOT` | 罚球 |
| `Goal_Left/Right` | `OUR/THEIR_GOAL` | 进球 |
| `GameOver` | `GAME_OVER` | 比赛结束 |

**PlayModeGroup 分类（决定 Agent 行为策略）：**

| 分组 | 包含的模式 | 默认 Agent 行为 |
|------|-----------|----------------|
| `ACTIVE_BEAM` | TheirGoal、左队BeforeKickOff | 主动 BEAM 到指定位置 |
| `PASSIVE_BEAM` | OurGoal、右队BeforeKickOff | 被动 BEAM（等待裁判信号） |
| `OUR_KICK` | 所有我方开球类模式 | 执行进攻行为（`carry_ball`） |
| `THEIR_KICK` | 所有对方开球类模式 | 执行进攻行为（`carry_ball`） |
| `OTHER` | PlayOn、GameOver | 正常比赛行为 |

---

## 5. 通信协议详解

### 5.1 协议格式

所有消息使用 **长度前缀 TCP** 协议：

```
[4字节大端整数：消息长度] + [消息字节内容（UTF-8编码）]
```

消息内容是 **S-expression（Lisp 风格括号表达式）** 格式。

### 5.2 Agent 初始化消息（Client → Server）

Agent 连接后**立即发送**一次 init 消息：

```
(init T1 TeamA 1)
     │   │     │
     │   │     └── 球员编号（1-11）
     │   └──────── 队伍名称
     └──────────── 机器人类型（T1 / PiPlus / K1 / ant）
```

### 5.3 Server → Client 感知消息结构

每个仿真步，Server 向每个 Agent 发送一条感知消息，包含以下所有字段：

```lisp
(GS
  (pm PlayOn)               ; 当前游戏模式
  (t 123.456)               ; 比赛时间（秒）
  (sl 2)                    ; 左队得分
  (sr 1)                    ; 右队得分
  (tn_l TeamA)              ; 左队队名
  (tn_r TeamB)              ; 右队队名
)
(HJ
  (n HeadYaw)    (ax 0.0)   ; 关节名称 + 当前角度（度）
  (n HeadPitch)  (ax 0.0)
  (n LShoulderPitch) (ax 1.4)
  ; ... 所有 23 个关节（T1）
)
(pos 2.1 0.0 0.35)          ; 机器人全局位置 [x, y, z]（米）
(quat 0.0 0.0 0.0 1.0)      ; 姿态四元数 [x, y, z, w]
(GYR
  (n torso)
  (rt 0.0 0.0 0.0)          ; 陀螺仪角速度 [roll, pitch, yaw]（度/秒）
)
(ACC
  (n torso)
  (a 0.0 0.0 9.81)          ; 加速度计 [x, y, z]（m/s²）
)
(See
  (B (pol 1.5 30.0 -10.0))  ; 球的极坐标 [距离(m), 水平角(度), 垂直角(度)]
  (F1L (pol ...))            ; 左侧旗杆 1
  (G1L (pol ...))            ; 左侧球门柱 1
  ; ... 其他可视目标
)
```

**T1 机器人 23 个关节顺序：**

```
HeadYaw, HeadPitch,
LShoulderPitch, LShoulderRoll, LElbowYaw, LElbowPitch,
RShoulderPitch, RShoulderRoll, RElbowYaw, RElbowPitch,
TorsoPitch (腰部),
LHipYaw, LHipRoll, LHipPitch, LKneePitch, LAnklePitch, LAnkleRoll,
RHipYaw, RHipRoll, RHipPitch, RKneePitch, RAnklePitch, RAnkleRoll
```

### 5.4 Client → Server 动作消息结构

每个仿真步，Agent 发送一条包含多个子命令的动作消息：

#### PD 关节控制命令

```lisp
(HeadYaw 0.0 0.0 300.0 1.0 0.0)
  │       │   │   │     │   └── 力矩补偿（通常 0.0）
  │       │   │   │     └────── kd（微分增益）
  │       │   │   └──────────── kp（比例增益）
  │       │   └──────────────── 速度目标（通常 0.0）
  │       └──────────────────── 位置目标（度）
  └──────────────────────────── 关节名称
```

一帧通常包含所有 23 个关节的命令，拼接为一个字符串发送：

```
(HeadYaw 0.0 0.0 300.0 1.0 0.0)(HeadPitch 0.0 0.0 300.0 1.0 0.0)...(RAnkleRoll 0.4 0.0 25.0 0.6 0.0)
```

**Walk 技能使用的增益：** `kp=25, kd=0.6`
**Neutral/GetUp 技能使用的增益：** `kp=150, kd=1`

#### Beam 定位命令

在开球前/进球后，Agent 通过 beam 命令传送到指定位置：

```lisp
(beam 2.0 -1.5 0.0)
        │    │    └── 朝向角度（度，相对于场地坐标）
        │    └──────── y 坐标（米）
        └───────────── x 坐标（米）
```

Beam 命令和关节命令可以在同一帧中发送（拼接在一起）。

### 5.5 单个仿真步完整交互时序

```
仿真步 N:
  Server
    │ 1. 物理仿真更新（MuJoCo step）
    │ 2. 裁判判断游戏状态，更新 PlayMode
    │ 3. 编码所有 Agent 的感知数据（S-expression）
    │ 4. 向每个 Agent 发送感知消息（TCP）
    │
  Client (每个 Agent 独立处理)
    │ 5. recv() 接收感知消息
    │ 6. WorldParser.parse() 解析 S-expression
    │ 7. World.update() 更新内部世界状态
    │ 8. DecisionMaker.update_current_behavior() 决策
    │    ├── 判断是否需要 GetUp
    │    ├── 判断当前 PlayMode 和 PlayModeGroup
    │    └── 调用对应 Skill（Walk/Neutral/GetUp）
    │ 9. Skill 计算目标关节角度，写入 robot.motor_targets
    │ 10. robot.commit_motor_targets_pd() 格式化 PD 命令
    │ 11. server.send() 发送动作消息（TCP）
    │
  Server
    └── 12. 接收所有 Agent 的动作，执行下一仿真步
```

### 5.6 坐标系约定

```
场地坐标系（全局）：
  - X 轴：沿场地长度方向，指向对方球门（正向进攻方向）
  - Y 轴：沿场地宽度方向
  - Z 轴：垂直向上
  - 原点：场地中心

HL Adult 场地尺寸：14m（长）× 9m（宽）
  - 我方球门：x = -7.0
  - 对方球门：x = +7.0

注意：右队（Second Team）的坐标系在 X-Y 平面旋转 180°，
即左队的 "对方球门" 在右队视角也是 "对方球门"。
```

---

## 6. 查看比赛

### 6.1 内置 MuJoCo Viewer（推荐）

Server 启动后默认会弹出 MuJoCo 可视化窗口：

- **鼠标左键拖动**：旋转视角
- **鼠标右键拖动**：平移视角
- **滚轮**：缩放
- **空格键**：暂停/继续仿真
- **Ctrl+R**：重置仿真

如果不需要可视化（服务器环境），启动时加 `-v False`。

### 6.2 停止比赛

```bash
# 停止所有 agent 进程
bash /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim/kill.sh

# 停止 server
pkill -f rcssservermj

# 或直接 Ctrl+C（在 server 终端）
```

---

## 7. 常见问题排查

**Q: Agent 连接失败，提示 "Connection refused"**

- 确认 Server 已先启动
- 确认 Server 绑定地址和 Client 连接地址一致（都用 `127.0.0.1` 或都用 `localhost`）
- 确认端口号一致（默认 60000）

**Q: 仿真运行极慢**

- 关闭 MuJoCo viewer：`-v False`
- 减少并发 agent 数量
- 检查 CPU 核心数，`export OMP_NUM_THREADS=1` 防止 numpy 占用过多线程

**Q: Agent 一直在 BEFORE_KICK_OFF 状态无法开球**

- 这是**正常现象**！比赛不会自动开始，必须手动触发
- 点击 MuJoCo Viewer 窗口，按 **K**（左队开球）或 **J**（右队开球）
- 按 **H** 可以显示操作帮助菜单确认按键绑定
- 如果没有 Viewer（`-v False`），用脚本向 Monitor 端口（60001）发 `(kickOff Left)` 命令

**Q: 机器人倒地不起**

- GetUp 技能会在检测到倒地后自动触发（陀螺仪角速度 < 2.5 rad/s 时激活）
- 确保 `get_up_front.yaml` 和 `get_up_back.yaml` 文件存在

**Q: 两队队名相同导致 Server 拒绝连接**

- 确保 `-t TeamA` 和 `-t TeamB` 使用不同的队伍名称
