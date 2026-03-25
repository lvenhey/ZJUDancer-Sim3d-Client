#!/bin/bash
# ZJUDancer Sim 一键环境配置脚本
# 用法：bash setup_env.sh
# 需要已安装 conda

set -e

ENV_NAME="zjudancer"
SIM_DIR="$(cd "$(dirname "$0")" && pwd)"
SERVER_DIR="$SIM_DIR/RCSSServerMJ"
CLIENT_DIR="$SIM_DIR/dancer-mujocosim"

echo "========================================"
echo " ZJUDancer Sim 环境配置"
echo " SIM 目录: $SIM_DIR"
echo "========================================"

# 1. 创建 conda 环境
echo ""
echo "[1/5] 创建 conda 虚拟环境 (Python 3.13)..."
if conda env list | grep -q "^$ENV_NAME "; then
    echo "  环境 '$ENV_NAME' 已存在，跳过创建。"
    echo "  如需重建，请先运行: conda env remove -n $ENV_NAME"
else
    conda create -n "$ENV_NAME" python=3.13 -y
    echo "  环境 '$ENV_NAME' 创建成功。"
fi

# 2. 激活环境并获取 Python 路径
echo ""
echo "[2/5] 获取环境 Python 路径..."
PYTHON=$(conda run -n "$ENV_NAME" which python)
PIP=$(conda run -n "$ENV_NAME" which pip)
echo "  Python: $PYTHON"
echo "  Pip: $PIP"

# 3. 安装 Server 依赖
echo ""
echo "[3/5] 安装 Server (RCSSServerMJ) 依赖..."
conda run -n "$ENV_NAME" pip install numpy "mujoco==3.5.0" PyOpenGL websockets
conda run -n "$ENV_NAME" pip install -e "$SERVER_DIR"
echo "  Server 依赖安装完成。"

# 4. 安装 Client 依赖
echo ""
echo "[4/5] 安装 Client (dancer-mujocosim) 依赖..."
conda run -n "$ENV_NAME" pip install \
    "numpy>=2.3.3,<3.0.0" \
    "scipy>=1.16.1,<2.0.0" \
    "pyyaml>=6.0.2,<7.0.0" \
    "onnx>=1.19.0,<2.0.0" \
    "onnxruntime>=1.23.0,<2.0.0" \
    black flake8 pylint
echo "  Client 依赖安装完成。"

# 5. 验证安装
echo ""
echo "[5/5] 验证安装..."
conda run -n "$ENV_NAME" rcssservermj --help > /dev/null 2>&1 && echo "  [OK] rcssservermj 命令可用" || echo "  [FAIL] rcssservermj 命令不可用，请检查 Server 安装"
conda run -n "$ENV_NAME" python -c "import mujoco; print('  [OK] MuJoCo', mujoco.__version__)"
conda run -n "$ENV_NAME" python -c "import onnxruntime; print('  [OK] ONNX Runtime', onnxruntime.__version__)"
conda run -n "$ENV_NAME" bash -c "cd $CLIENT_DIR && python -c 'from mujococodebase.agent import Agent; print(\"  [OK] Client 包导入成功\")'"

echo ""
echo "========================================"
echo " 配置完成！"
echo " 激活环境：conda activate $ENV_NAME"
echo " 查看详细说明：cat ENVIRONMENT_SETUP.md"
echo "========================================"
