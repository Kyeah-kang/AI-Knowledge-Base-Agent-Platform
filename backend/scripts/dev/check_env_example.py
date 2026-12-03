"""校验 .env.example 与 Settings 配置类是否一致。

用法（在 backend 目录下）：

    python scripts/dev/check_env_example.py

退出码 0 = 一致；1 = 有差异。可挂进 CI，防止加了配置却忘了更新示例。

设计要点：
1. 同时识别「激活项」和「注释项」（`# KEY=...` 也算已声明）。
   注释项代表「有默认值的可调参数」，同样属于契约的一部分 ——
   新人看不到的开关，等于不存在。
2. @property 不会出现在 model_fields 里，天然排除，不需要额外处理。
3. 白名单只用于「合理例外」，不要拿它掩盖「忘了写」。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# 让脚本能 import 到 app 包（backend 是项目根）
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.core.config import Settings  # noqa: E402

# .env.example 里允许出现、但不属于 Settings 的键。
# 每条都要写清为什么，否则白名单会变成垃圾场。
ALLOW_EXTRA: set[str] = {
    # docker compose 专用：初始化数据库容器时使用，应用本身不读
    "MYSQL_ROOT_PASSWORD",
    "MYSQL_IMAGE",
    "PG_IMAGE",
    "REDIS_IMAGE",
    # 前端构建期变量（Vite 在 build 时注入，不经过后端 settings）
    "VITE_API_BASE_URL",
}

# 允许缺失的 Settings 字段：必须是「内部实现细节，用户不该配」的。
ALLOW_MISSING: set[str] = set()

KEY_RE = re.compile(r"^\s*([A-Z][A-Z0-9_]*)\s*=")


def parse_env_keys(path: Path) -> set[str]:
    """提取 .env.example 中声明的键，注释掉的也算。

    `# MAX_UPLOAD_SIZE_MB=50` 和 `MAX_UPLOAD_SIZE_MB=50` 同等对待：
    前者表示「有默认值的可选项」，后者表示「需要用户填」。
    """
    keys: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        # 去掉注释前缀后再匹配，这样注释掉的键也能被识别
        candidate = line.lstrip()
        if candidate.startswith("#"):
            candidate = candidate.lstrip("#").strip()
        match = KEY_RE.match(candidate)
        if match:
            keys.add(match.group(1))
    return keys


def main() -> int:
    env_path = Path(__file__).resolve().parents[2] / ".env.example"
    if not env_path.exists():
        print(f"找不到 {env_path}")
        return 1

    env_keys = parse_env_keys(env_path)
    cfg_keys = set(Settings.model_fields.keys())

    missing = sorted(cfg_keys - env_keys - ALLOW_MISSING)
    extra = sorted(env_keys - cfg_keys - ALLOW_EXTRA)

    if not missing and not extra:
        print(f"OK: {len(cfg_keys)} 个配置字段与 .env.example 完全一致")
        return 0

    if missing:
        print("[缺失] 配置类里有，但 .env.example 没声明（用户不会知道有这个开关）：")
        for key in missing:
            print(f"  + {key}")
    if extra:
        print("[多余] .env.example 里有，但配置类没定义（填了也不生效）：")
        for key in extra:
            print(f"  - {key}")

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
