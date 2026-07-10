"""公共路径注入模块。

所有 bid-skill 脚本在 import 任何 app 模块之前，先 import 此模块。
它将 bid-skill 根目录加入 sys.path，使 bid-skill/app/ 下的所有模块可直接引用。

同时：
  - 统一设置 UTF-8 编码，解决 Windows 环境下中文输出乱码问题
  - 自动加载 .env 文件中的环境变量（DEEPSEEK_API_KEY 等）

注意：bid-skill 拥有自己的 app/ 副本，不再依赖 bid/app/。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

# ── UTF-8 编码统一设置（Windows 环境必需）──
os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

# bid-skill/scripts/_path_setup.py → parents[0] = scripts → parents[1] = bid-skill
SKILL_ROOT = Path(__file__).resolve().parents[1]

if str(SKILL_ROOT) not in sys.path:
    sys.path.insert(0, str(SKILL_ROOT))

# ── 自动加载 .env 文件 ──
def _load_env():
    _ENV_PATH = SKILL_ROOT / ".env"
    if not _ENV_PATH.exists():
        return
    with open(_ENV_PATH, "r", encoding="utf-8") as _f:
        for _line in _f:
            _line = _line.strip()
            if not _line or _line.startswith("#"):
                continue
            if "=" in _line:
                _key, _value = _line.split("=", 1)
                _key = _key.strip()
                _value = _value.strip().strip('"').strip("'")
                if _key not in os.environ:
                    os.environ[_key] = _value

_load_env()
