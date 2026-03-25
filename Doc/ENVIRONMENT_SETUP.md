# ZJUDancer Sim 环境配置指南

本文档说明如何创建 conda 虚拟环境并配置 Server（RCSSServerMJ）和 Client（dancer-mujocosim）所需的全部依赖。

---

## 版本约束说明

| 组件 | Python 版本要求 |
|------|----------------|
| Server (RCSSServerMJ) | `>= 3.10` |
| Client (dancer-mujocosim) | `>= 3.13, < 3.14` |

**结论：使用 Python 3.13**，同时满足两者要求。

---

## 方式一：一键脚本安装（推荐）

在 `Sim/` 目录下执行：

```bash
bash setup_env.sh
```

脚本会自动完成以下所有步骤。

---

## 方式二：手动步骤

### 第 1 步：创建 conda 虚拟环境

```bash
conda create -n zjudancer python=3.13 -y
conda activate zjudancer
```

### 第 2 步：安装 Server（RCSSServerMJ）

```bash
cd /home/eric/Desktop/zjudancer/Sim/RCSSServerMJ

# 安装核心依赖
pip install numpy "mujoco==3.5.0"

# 以 editable 模式安装 server 包（注册 rcssservermj 命令）
pip install -e .

# 可选：安装内置 MuJoCo 可视化 viewer 支持
pip install PyOpenGL

# 可选：安装 WebSocket 协议支持
pip install websockets
```

### 第 3 步：安装 Client（dancer-mujocosim）

```bash
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim

# 安装核心依赖
pip install \
  "numpy>=2.3.3,<3.0.0" \
  "scipy>=1.16.1,<2.0.0" \
  "pyyaml>=6.0.2,<7.0.0" \
  "onnx>=1.19.0,<2.0.0" \
  "onnxruntime>=1.23.0,<2.0.0"

# 安装开发工具（可选，用于代码检查）
pip install black flake8 pylint

# 安装打包工具（可选，用于 build_binary.sh）
pip install "pyinstaller>=6.16.0,<7.0.0"
```

> **关于 onnxruntime-gpu**：如果你的机器有 NVIDIA GPU 并已安装 CUDA，可以替换 onnxruntime 为 GPU 版本以加速神经网络推理：
> ```bash
> pip uninstall onnxruntime
> pip install "onnxruntime-gpu>=1.23.0,<2.0.0"
> ```
> 注意：onnxruntime-gpu 要求 CUDA 11.x 或 12.x，需与你的 CUDA 版本匹配。

### 第 4 步：验证安装

```bash
# 验证 server 安装
rcssservermj --help

# 验证 mujoco 可用
python -c "import mujoco; print('MuJoCo version:', mujoco.__version__)"

# 验证 onnxruntime 可用
python -c "import onnxruntime; print('ONNX Runtime version:', onnxruntime.__version__)"

# 验证 client 包可导入
cd /home/eric/Desktop/zjudancer/Sim/dancer-mujocosim
python -c "from mujococodebase.agent import Agent; print('Client import OK')"
```

---

## 依赖汇总

| 包名 | 版本要求 | 用途 |
|------|----------|------|
| numpy | >=2.3.3 | 数值计算 |
| mujoco | ==3.5.0 | 物理仿真引擎（Server 核心） |
| scipy | >=1.16.1 | 旋转/坐标变换 |
| pyyaml | >=6.0.2 | 加载 keyframe YAML 文件 |
| onnx | >=1.19.0 | ONNX 模型格式 |
| onnxruntime | >=1.23.0 | 神经网络推理（步态模型） |
| PyOpenGL | 最新 | Server 内置 MuJoCo viewer（可选） |
| websockets | 最新 | WebSocket 通信协议（可选） |
| pyinstaller | >=6.16.0 | 将 client 打包为二进制（可选） |
| black/flake8/pylint | 最新 | 开发工具（可选） |

---

## 常见问题

**Q: `mujoco==3.5.0` 安装失败？**

检查 pip 版本：`pip install --upgrade pip`，然后重试。如果系统没有 OpenGL，内置 viewer 无法使用，但仿真本身不受影响。

**Q: Python 3.13 找不到？**

```bash
conda install -c conda-forge python=3.13
```
或先更新 conda：`conda update conda`

**Q: `rcssservermj` 命令找不到？**

确保 conda 环境已激活，且在 RCSSServerMJ 目录下执行了 `pip install -e .`。

**Q: onnxruntime-gpu 安装失败？**

使用 CPU 版本即可正常运行，性能对 3v3 比赛足够：
```bash
pip install "onnxruntime>=1.23.0,<2.0.0"
```
