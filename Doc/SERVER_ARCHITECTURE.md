# RCSSServerMJ 服务器工作原理详解

---

## 目录

1. [系统架构概览](#1-系统架构概览)
2. [启动流程](#2-启动流程)
3. [主循环详解](#3-主循环详解)
4. [Agent 连接与生命周期](#4-agent-连接与生命周期)
5. [物理仿真（MuJoCo）](#5-物理仿真mujoco)
6. [感知生成](#6-感知生成)
7. [动作解析与执行](#7-动作解析与执行)
8. [比赛规则与裁判](#8-比赛规则与裁判)
9. [场地与世界构建](#9-场地与世界构建)
10. [Monitor 系统](#10-monitor-系统)
11. [线程模型与同步](#11-线程模型与同步)
12. [关键类继承关系](#12-关键类继承关系)

---

## 1. 系统架构概览

```
┌─────────────────────────── RCSSServerMJ ───────────────────────────┐
│                                                                     │
│  ┌──────────────┐   TCP :60000   ┌────────────────────────────┐    │
│  │  Agent Client │ ◄──────────►  │  RemoteSoccerAgent         │    │
│  │  (dancer-     │               │  ├─ ActionParser (解析动作) │    │
│  │   mujocosim)  │               │  └─ PerceptionEncoder      │    │
│  └──────────────┘               │     (编码感知)              │    │
│                                  └─────────────┬──────────────┘    │
│                                                │                    │
│  ┌──────────────┐   TCP :60001   ┌────────────┴───────────────┐    │
│  │  Monitor      │ ◄──────────►  │  SimServer (主循环)        │    │
│  │  Client       │               │  ├─ _parallel_update_loop  │    │
│  └──────────────┘               │  └─ _sequential_update_loop│    │
│                                  └─────────────┬──────────────┘    │
│                                                │                    │
│                 ┌──────────────────────────────┴──────────┐        │
│                 │  SoccerSimulation                        │        │
│                 │  ├─ MuJoCo 物理引擎                     │        │
│                 │  ├─ SoccerReferee (裁判)                 │        │
│                 │  ├─ SoccerField (场地定义)               │        │
│                 │  ├─ SoccerRuleBook (规则)                │        │
│                 │  ├─ SoccerGameState (比赛状态)           │        │
│                 │  └─ SoccerBall + SoccerAgent[] (物体)    │        │
│                 └─────────────────────────────────────────┘        │
└─────────────────────────────────────────────────────────────────────┘
```

**核心源码文件路径**（均在 `RCSSServerMJ/src/rcsssmj/` 下）：

| 文件 | 职责 |
|------|------|
| `__main__.py` | 入口，解析命令行参数，创建并启动 server |
| `server/server.py` | `SimServer` 类，主循环、agent/monitor 管理 |
| `sim/simulation.py` | `BaseSimulation`，MuJoCo 仿真、感知生成 |
| `games/soccer/sim/soccer_sim.py` | `SoccerSimulation`，足球特定仿真逻辑 |
| `games/soccer/sim/soccer_referee.py` | 裁判，管理比赛状态转换 |
| `games/soccer/sim/soccer_game_state.py` | 比赛状态（比分、play mode、时间） |
| `games/soccer/server/soccer_server.py` | `SoccerSimServer`，注册 TCP 监听 |
| `server/action_parser.py` | 解析 agent 发来的动作消息 |
| `server/perception_encoder.py` | 将感知对象编码为 S-expression 字节流 |
| `sim/sim_agent.py` | `SimAgent`，仿真中的 agent 实例 |
| `sim/perceptions.py` | 感知数据结构定义 |
| `sim/actions.py` | 动作数据结构（MotorAction 等） |

---

## 2. 启动流程

**入口**：`__main__.py:31-83`

```python
def soccer_sim() -> None:
    # 1. 解析命令行参数
    args = parser.parse_args()
    #    -a/--host:       服务器地址 (默认 127.0.0.1)
    #    -c/--aport:      agent 端口 (默认 60000)
    #    -m/--mport:      monitor 端口 (默认 60001)
    #    -S/--sequential: 顺序模式
    #    -s/--sync:       同步模式
    #    -r/--realtime:   实时模式 (默认 True)
    #    -v/--render:     启动内置 MuJoCo 渲染器 (默认 True)
    #    -f/--field:      场地版本
    #    -b/--rules:      规则版本 (默认 FIFA)

    # 2. 创建游戏组件
    rule_book = create_soccer_rule_book(args.rules)     # 规则手册
    soccer_field = create_soccer_field(args.field)       # 场地定义
    referee = SoccerReferee()                            # 裁判
    sim = SoccerSimulation(soccer_field, rule_book, referee)  # 仿真实例

    # 3. 创建服务器
    server = SoccerSimServer(sim, args.host, args.aport, args.mport, ...)

    # 4. 注册 SIGINT 处理，启动服务器
    server.run()
```

### `server.run()` 做了什么（`server.py:115-168`）

```
server.run()
├── 绑定 TCP 端口（agent:60000, monitor:60001）
├── 启动连接监听线程（等待 agent/monitor 连接）
├── 启动仿真线程 → _run_simulation()
│   ├── sim.init()  → 创建 MuJoCo 世界
│   ├── 启动 MuJoCo 内置渲染器（可选）
│   └── 进入主循环（parallel 或 sequential）
├── 等待仿真线程结束
└── 清理：断开所有连接，关闭仿真
```

---

## 3. 主循环详解

Server 有两种运行模式，由 `sequential_mode` 参数控制。

### 3.1 并行模式（默认）

`_parallel_update_loop()`（`server.py:243-297`）

每个仿真周期（默认 5ms = 200Hz）：

```
while not shutdown:
    ┌─────────────────────────────────────────────┐
    │ ① 分类 Agent 状态                           │
    │    connected / ready / active / disconnected │
    ├─────────────────────────────────────────────┤
    │ ② 处理断开的 Agent（从仿真移除）            │
    ├─────────────────────────────────────────────┤
    │ ③ 激活就绪的 Agent（加入仿真世界）          │
    ├─────────────────────────────────────────────┤
    │ ④ 生成感知 sim.generate_perceptions()       │
    │    → 读取 MuJoCo 状态，计算每个 agent 的    │
    │      关节角度、IMU 数据、视觉感知            │
    ├─────────────────────────────────────────────┤
    │ ⑤ 等待实时时间（如果 real_time=True）       │
    ├─────────────────────────────────────────────┤
    │ ⑥ 收集 Agent 动作                           │
    │    → 从每个 agent 的队列中取出已解析的动作   │
    │    → sync 模式下会阻塞等待所有 agent 响应   │
    ├─────────────────────────────────────────────┤
    │ ⑦ 发送感知给所有 active agent               │
    │    → 编码为 S-expression，TCP 发送           │
    ├─────────────────────────────────────────────┤
    │ ⑧ 收集 Monitor 命令                         │
    ├─────────────────────────────────────────────┤
    │ ⑨ 推进仿真 sim.step()                       │
    │    → 应用 agent 动作到 MuJoCo actuator       │
    │    → 执行 monitor 命令（如 kickoff）         │
    │    → mujoco.mj_step() 物理仿真              │
    │    → 裁判更新比赛状态                        │
    ├─────────────────────────────────────────────┤
    │ ⑩ 更新 Monitor（发送场景图信息）            │
    ├─────────────────────────────────────────────┤
    │ ⑪ 移除已断开的 Agent 和 Monitor             │
    └─────────────────────────────────────────────┘
```

### 3.2 顺序模式

`_sequential_update_loop()`（`server.py:299-350`）

与并行模式的关键区别：
- 先推进仿真（`sim.step()`），**然后**再激活就绪 agent
- 感知在仿真步之后立刻生成并发送（给 agent 最长的思考时间）

### 3.3 时间控制

```python
# MuJoCo 物理仿真步长
sim_timestep = self.sim.timestep  # 来自 world.xml: <option timestep="0.005"/>
                                   # 即 5ms 一步，200Hz

# 实时模式下等待
if self.real_time:
    time.sleep(max(0, sim_timestep - (time.time() - cycle_start) - 0.0001))
```

**sync_mode 自动启用规则**（`server.py:91`）：
```python
self.sync_mode = sync_mode or sequential_mode or not real_time
```
非实时模式会强制启用 sync_mode。

---

## 4. Agent 连接与生命周期

### 4.1 Agent 状态机

```
    TCP连接建立          收到 init 消息           server 激活
  ┌──────────┐     ┌──────────────────┐     ┌──────────────┐
  │          │     │                  │     │              │
  │   INIT   │ ──► │     READY        │ ──► │    ACTIVE    │
  │          │     │                  │     │              │
  └──────────┘     └──────────────────┘     └──────┬───────┘
                                                    │
                                                    │ 断开/错误
                                                    ▼
                                             ┌──────────────┐
                                             │ DISCONNECTED │
                                             └──────────────┘
```

### 4.2 连接过程

1. **TCP 连接**：`TCPConnectionListener` 在端口 60000 上监听，每个新连接创建一个 `RemoteSoccerAgent` 实例
2. **Init 消息**：Agent 发送 `(init T1 teamA 1)`，server 的 `ActionParser.parse_init()` 解析：
   ```python
   # action_parser.py:31-50
   # 解析格式: (init <robot_model> <team_name> <player_no>)
   InitRequest(model_name="T1", team_name="teamA", player_no=1)
   ```
3. **激活**：Server 在主循环中检测到 READY 状态的 agent，调用 `agent.activate(sim)`：
   - 加载对应的 robot.xml（根据 `model_name` = "T1" 或 "PiPlus"）
   - 将机器人模型附加到 MuJoCo 世界（`sim._attach_agent()`）
   - 重新编译 MuJoCo 模型（因为添加了新 body）
   - 绑定 agent 的传感器和执行器

### 4.3 每周期通信

```
Agent Client                        Server
    │                                  │
    │ ◄──── TCP: 感知消息 ────────────│  (server 编码并发送)
    │       [4字节长度][S-expression]  │
    │                                  │
    │──── TCP: 动作消息 ────────────► │  (server 解析并缓存)
    │     [4字节长度][S-expression]    │
    │                                  │
```

**消息格式**：前 4 字节为 big-endian 无符号整数表示消息体长度，后跟 UTF-8 编码的 S-expression 字符串。

---

## 5. 物理仿真（MuJoCo）

### 5.1 仿真步骤

`simulation.py:269-307` — `step()` 方法：

```python
def step(self, monitor_commands):
    # ① 应用上一周期收集的 agent 动作
    for agent in self.sim_agents:
        for action in agent.actions:
            action.perform(self)    # 调用 ctrl_motor() 设置 MuJoCo actuator

    # ② 推进 MuJoCo 物理仿真
    mujoco.mj_step(self._mj_model, self._mj_data)

    # ③ 通知仿真对象（球的物理状态更新等）
    for obj in self.sim_objects:
        obj.post_step(self._mj_model, self._mj_data)

    # ④ 执行 monitor 命令（kickoff、移动球等）
    for command in monitor_commands:
        command.perform(self)
```

### 5.2 PD 控制器

`MotorAction.perform()` 调用 `ctrl_motor()`，其 PD 控制公式：

```
applied_torque = kp * (q_target - q_current) + kd * (dq_target - dq_current) + tau
```

对应 MuJoCo 的三种 actuator：
- `motor`（`*_tau`）：直接力矩
- `position`（`*_pos`）：位置伺服
- `velocity`（`*_vel`）：速度伺服

每个关节有三个 actuator，PD 控制通过组合设置这三个 actuator 的控制信号实现。

### 5.3 世界参数

来自 `world.xml`：
```xml
<option timestep="0.005"    <!-- 5ms 仿真步长 -->
        density="1.2"       <!-- 空气密度 -->
        viscosity="0.00002" <!-- 空气粘度 -->
/>
```

球的物理参数：
```xml
<geom name="ball" size="0.11" mass="0.41"
      friction="0.4 0.01 0.01" condim="6" priority="1"
      solref="-5000 -20" type="sphere"/>
```

---

## 6. 感知生成

### 6.1 感知生成时机

`generate_perceptions()` 在每个仿真周期被调用（`simulation.py:309`），但视觉感知不是每步都生成：

```python
gen_vision = self._frame_id % self.vision_interval == 0
# vision_interval 默认为 1，即每隔 1 步生成一次视觉
# 实际效果：每 2 个仿真步生成一次视觉感知
```

### 6.2 完整感知消息内容

以下是 server 发给 agent 的完整感知消息结构：

```
(time (now 12.34))                              ← 仿真时间
(GS (t 12.34)(pm play_on)(tl teamA)(tr teamB)  ← 比赛状态
    (sl 0)(sr 0))
(HJ (n q_hj1)(ax 0.00)(vx 0.00))              ← 关节状态（每关节一条）
(HJ (n q_hj2)(ax 5.30)(vx -1.20))
...（T1 有 23 条，PiPlus 有 20 条）
(GYR (n torso_gyro)(rt 0.05 -0.12 0.00))      ← 陀螺仪（角速度，度/s）
(ACC (n torso_acc)(a 0.01 -0.03 9.80))         ← 加速度计（m/s²）
(quat (n torso_quat)(q 1.00 0.00 0.00 0.00))  ← 躯干四元数 [w,x,y,z]（作弊传感器）
(pos (n torso_pos)(p 0.00 0.00 0.67))          ← 躯干位置 [x,y,z]（作弊传感器）
(See (B (pol 5.20 -15.30 -2.10))               ← 视觉感知（每 2 步一次）
     (l_luf (pol 45.20 -30.00 -1.50))
     (g_rup (pol 17.55 -3.33 4.31))
     (P (team teamB)(id 1)
        (head-vismarker (pol 16.98 -0.21 3.19))
        (lfoot-vismarker (pol 16.95 -0.51 1.32))
        (rfoot-vismarker (pol 17.01 0.10 1.28))))
```

### 6.3 各感知类型的生成逻辑

#### 关节状态（HJ）

`simulation.py:363-402`

遍历机器人 XML 中定义的所有 sensor：
- `mjSENS_JOINTPOS`：关节位置 → 转换为度数（`np.degrees()`）
- `mjSENS_JOINTVEL`：关节速度 → 转换为度/s
- `mjSENS_GYRO`：陀螺仪角速度 → 度/s
- `mjSENS_ACCELEROMETER`：加速度 → m/s²
- `mjSENS_FRAMEQUAT`：四元数 [w,x,y,z]
- `mjSENS_FRAMEPOS`：位置 [x,y,z]

编码为 S-expression：
```python
# JointStatePerception.to_sexp()
'(HJ (n {name})(ax {angle_deg})(vx {vel_deg_s}))'
```

#### 视觉感知（See）

详见 [VISION_DATA_FLOW.md](VISION_DATA_FLOW.md)。

简要流程：
1. 收集所有 vismarker 的世界坐标
2. 获取 agent 相机 site 的世界位姿
3. 变换到相机坐标系
4. 转为极坐标
5. 按 ±60° 视野过滤
6. 编码为 `(See ...)` S-expression

#### 比赛状态（GS）

```python
# soccer_perceptions.py:61-70
'(GS (t {play_time})(pm {play_mode})(tl {left_team})(tr {right_team})(sl {score_left})(sr {score_right}))'
```

### 6.4 数值精度

| 感知类型 | 截断精度 |
|----------|----------|
| 关节角度/速度 | 2 位小数 |
| 陀螺仪 | 2 位小数 |
| 加速度 | 2 位小数 |
| 四元数 | 3 位小数 |
| 位置 | 3 位小数 |
| 视觉距离/角度 | 2 位小数 |

截断方式：`trunc2(val) = int(val * 100) / 100.0`（向零截断，非四舍五入）

---

## 7. 动作解析与执行

### 7.1 Agent 发送的动作格式

```lisp
(motor_name target_pos_deg target_vel_deg kp kd tau)
(beam x y theta)
(say message)
```

### 7.2 解析流程

`action_parser.py:72-94` + `soccer_action_parser.py:14-28`

```python
# 关节动作：6 个元素
if n_elements == 6:
    return MotorAction(
        model_prefix + node.get_str(0),     # actuator 名 (如 "agent_1_he1")
        radians(node.get_float(1)),          # q: 目标位置（度→弧度）
        radians(node.get_float(2)),          # dq: 目标速度（度→弧度/s）
        node.get_float(3),                   # kp: 位置增益
        node.get_float(4),                   # kd: 速度增益
        node.get_float(5),                   # tau: 额外力矩
    )

# Beam 动作（瞬移到指定位置）
if node[0] == b'beam' and n_elements == 4:
    return BeamAction(prefix + 'beam', (x, y, radians(theta)))

# Say 动作（语音通信）
if node[0] == b'say':
    return SayAction(prefix + 'say', message)
```

**重要**：Client 发送的角度单位是**度**，Server 在解析时通过 `radians()` 转换为弧度再送入 MuJoCo。

### 7.3 MotorAction 执行

`actions.py:118-119` → `sim_interfaces.py:8-40`

```python
def perform(self, ai):
    ai.ctrl_motor(self.actuator_name, self.q, self.dq, self.kp, self.kd, self.tau)
```

`ctrl_motor` 实现 PD 控制：
```
torque = kp * (q - q_current) + kd * (dq - dq_current) + tau
```

通过设置 MuJoCo 的三个 actuator 控制信号实现：
- `{name}_pos` actuator → 设为 `q` × `kp`
- `{name}_vel` actuator → 设为 `dq` × `kd`
- `{name}_tau` actuator → 设为 `tau`

### 7.4 Beam 动作

允许 agent 在特定 play mode 下（如 BEFORE_KICK_OFF）瞬移到指定位置：
- 设置 freejoint 的 `qpos` 直接移动机器人
- 需要在裁判允许的 play mode 下才能执行

---

## 8. 比赛规则与裁判

### 8.1 比赛状态（Play Mode）

`play_mode.py` 定义了比赛模式：

| Play Mode | 含义 |
|-----------|------|
| `BeforeKickOff` | 开球前 |
| `KickOff_Left` / `KickOff_Right` | 某队开球 |
| `PlayOn` | 比赛进行中 |
| `KickIn_Left` / `KickIn_Right` | 界外球 |
| `corner_kick_left` / `corner_kick_right` | 角球 |
| `goal_kick_left` / `goal_kick_right` | 球门球 |
| `Goal_Left` / `Goal_Right` | 进球 |
| `GameOver` | 比赛结束 |

### 8.2 裁判逻辑

`SoccerReferee` 在每个仿真步的 `step()` 中：

1. **进球检测**：检查球是否进入球门区域
2. **出界检测**：检查球是否越过边线/底线
3. **Play Mode 转换**：根据规则自动切换比赛状态
4. **定时器管理**：半场时间、进球后等待时间等

### 8.3 规则手册

`SoccerRuleBook` 定义规则参数（`soccer_rules.py`）：

| 参数 | FIFA 默认值 |
|------|------------|
| 半场时长 | 可配置 |
| 开球等待时间 | 可配置 |
| 进球后等待时间 | 可配置 |

---

## 9. 场地与世界构建

### 9.1 场地定义

`soccer_fields.py` 定义场地参数：

| 场地版本 | 尺寸 | 球门大小 | 用途 |
|----------|------|----------|------|
| FIFA | 105m × 68m | 标准 FIFA 尺寸 | 标准比赛 |
| HL Adult | 14m × 9m | 较小 | 人形机器人组 |

### 9.2 世界构建过程

`soccer_sim.py:131-396` — `_create_world()`

1. **加载基础世界**：`world.xml`（包含场地平面、球、光源）
2. **调整场地大小**：根据场地定义缩放 pitch 平面
3. **添加场地边缘地面**：防止机器人走出场外时掉落
4. **构建球门**：
   - 4 个立柱（前/后 × 左/右）
   - 6 个横梁（前/后顶、两侧顶、底部后方）
   - 侧面网（可选）
5. **添加视觉标记（vismarker）**：
   - 场地四角：`l_luf`, `l_llf`, `l_ruf`, `l_rlf`
   - 中线边线交点：`t_cuf`, `t_clf`
   - 中圈顶底：`x_cuc`, `x_clc`
   - 罚球点：`p_lpm`, `p_rpm`
   - 球门柱顶端：`g_lup`, `g_llp`, `g_rup`, `g_rlp`
   - 禁区线交点（8 个）
   - 罚球区线交点（8 个，如果定义了罚球区）

每个标记创建为名为 `{name}-vismarker` 的 MuJoCo site，位置根据场地尺寸计算。

### 9.3 机器人加载

当 agent 被激活时（`simulation.py:213-232`）：

```python
def _attach_agent(self, agent):
    # 在世界中创建一个 frame，将机器人 body 附加上去
    frame = self._mj_spec.worldbody.add_frame()
    frame.attach_body(agent.spec.body('torso'), agent.agent_id.prefix, '')
    # prefix 用于区分不同 agent 的同名 body/joint/actuator/sensor
    # 例如 agent_1_ + he1 → agent_1_he1
```

机器人 XML 来源：
- T1：`resources/robots/T1/robot.xml`
- PiPlus：`resources/robots/PiPlus/robot.xml`

---

## 10. Monitor 系统

### 10.1 监视器类型

1. **MuJoCo 内置渲染器**：`MujocoMonitor`，使用 mujoco viewer 直接渲染
2. **远程监视器**：`RemoteMonitor`，通过 TCP 60001 端口连接，可用于外部可视化

### 10.2 Monitor 命令

Monitor 可以发送命令控制比赛：
- `KickOff`：开球
- 移动球位置
- 其他比赛控制命令

### 10.3 场景图更新

每个仿真步后，server 将 MuJoCo 模型和数据的当前状态（`SceneGraph`）发送给所有活跃的 monitor。

---

## 11. 线程模型与同步

```
┌─────────────────────────────────────────────────┐
│ Main Thread                                      │
│  └── server.run()                                │
│       ├── 启动 connection listener threads       │
│       ├── 启动 sim_thread                        │
│       └── sim_thread.join() (等待结束)           │
├──────────────────────────────────────────────────┤
│ Sim Thread (sim_loop)                            │
│  └── _parallel_update_loop()                     │
│       └── 每 5ms 一次仿真循环                    │
├──────────────────────────────────────────────────┤
│ Agent Connection Listener Thread                 │
│  └── TCP accept → 为每个连接创建 agent thread    │
├──────────────────────────────────────────────────┤
│ Agent Receive Thread (每个 agent 一个)           │
│  └── 循环: recv → parse → 放入 action queue     │
├──────────────────────────────────────────────────┤
│ Monitor Connection Listener Thread               │
│  └── TCP accept → 为每个连接创建 monitor thread  │
├──────────────────────────────────────────────────┤
│ Monitor Thread (每个 monitor 一个)               │
│  └── 循环: recv → parse commands                 │
└──────────────────────────────────────────────────┘
```

**同步机制**：
- `self._mutex`（`Lock`）：保护 `_agents` 和 `_monitors` 列表
- Agent action queue：线程安全队列，agent 接收线程写入，sim 线程读取
- `sync_mode`：sim 线程是否阻塞等待所有 agent 动作

---

## 12. 关键类继承关系

```
BaseSimulation
 └── SoccerSimulation
      ├── SoccerField          (场地定义)
      ├── SoccerRuleBook       (规则)
      ├── SoccerReferee        (裁判)
      ├── SoccerGameState      (比赛状态)
      ├── SoccerBall           (球)
      └── SoccerAgent(s)       (场上机器人)

SimServer[SoccerSimulation]
 └── SoccerSimServer
      ├── SoccerActionParser   (动作解析)
      ├── DefaultPerceptionEncoder (感知编码)
      └── SoccerCommandParser  (Monitor 命令解析)

SimAgent
 └── SoccerAgent
      ├── markers: [(site_name, display_name), ...]  (vismarker)
      ├── spec: MjSpec        (机器人 XML 模型)
      ├── joints: [MjData.joint, ...]
      └── perceptions: [Perception, ...]

RemoteAgent[SoccerSimulation]
 └── RemoteSoccerAgent
      ├── ActionParser         (解析 TCP 收到的消息)
      ├── PerceptionEncoder    (编码要发送的感知)
      ├── action_queue         (线程安全动作队列)
      └── SimAgent             (绑定的仿真 agent)

Perception (感知基类)
 ├── TimePerception            → (time (now 12.34))
 ├── GameStatePerception       → (GS ...)
 ├── JointStatePerception      → (HJ ...)* (多条)
 ├── GyroPerception            → (GYR ...)
 ├── AccelerometerPerception   → (ACC ...)
 ├── OrientationPerception     → (quat ...)
 ├── PositionPerception        → (pos ...)
 ├── TouchPerception           → (TCH ...)
 └── VisionPerception          → (See ...)
      ├── ObjectDetection      → (name (pol d az el))
      └── AgentDetection       → (P (team ...) (id ...) (part (pol ...))...)

SimAction (动作基类)
 ├── MotorAction               → (joint q dq kp kd tau)
 ├── BeamAction                → (beam x y theta)
 └── SayAction                 → (say message)
```

---

## 附录：完整仿真一帧的时序

```
t=0.000s  Server
            ├── _filter_agents()         → 分类 agent 状态
            ├── _deactivate_agents()     → 移除断开的 agent
            ├── _activate_agents()       → 激活新连接的 agent
            ├── generate_perceptions()   → 读取 MuJoCo 状态，生成感知
            │   ├── TimePerception
            │   ├── GameStatePerception
            │   ├── JointStatePerception (遍历所有传感器)
            │   ├── GyroPerception
            │   ├── AccelerometerPerception
            │   ├── OrientationPerception
            │   ├── PositionPerception
            │   └── VisionPerception     (每 2 步一次)
            │       ├── 收集 vismarker 世界坐标
            │       ├── 获取 camera site 位姿
            │       ├── 世界坐标 → 相机坐标
            │       ├── 笛卡尔 → 极坐标
            │       └── ±60° FOV 过滤
            ├── sleep() 等待实时时间
            ├── _collect_actions()       → 从 agent 队列取动作
            ├── _send_perceptions()      → TCP 发送编码后的感知
            │   └── 对每个 agent:
            │       └── encode → [4字节长度][S-expression UTF-8]
            ├── sim.step()
            │   ├── 应用所有 agent 的 MotorAction
            │   │   └── ctrl_motor() → MuJoCo actuator ctrl
            │   ├── mujoco.mj_step()   → 物理仿真推进 5ms
            │   ├── post_step()        → 更新球等物体状态
            │   └── monitor_commands   → 执行 kickoff 等
            ├── _update_monitors()      → 发送 SceneGraph
            └── _remove_agents/monitors → 清理
t=0.005s  下一帧开始
```
