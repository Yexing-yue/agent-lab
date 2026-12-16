# -*- coding: utf-8 -*-
"""
配置加载。

刻意不做任何 fallback：缺少 OPENAI_API_KEY 时直接抛 ConfigError。
原因：评测数字必须来自真实 Agent 的运行，任何「没配置就返回模拟答案」的行为
都会让 metrics.json 变成无效数据。
"""
import os
from dataclasses import dataclass
from pathlib import Path

try:  # python-dotenv 是可选依赖；不装也能靠环境变量运行
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    """配置缺失或非法。程序应终止，不应降级为模拟输出。"""


@dataclass(frozen=True)
class Config:
    api_key: str
    base_url: str
    model: str
    max_rounds: int = 4
    timeout_s: float = 20.0
    max_retries: int = 2
    base_delay_s: float = 0.5

    def safe_summary(self) -> dict:
        """用于报告：绝不输出 api_key。"""
        return {
            "base_url": self.base_url,
            "model": self.model,
            "max_rounds": self.max_rounds,
            "timeout_s": self.timeout_s,
            "max_retries": self.max_retries,
            "base_delay_s": self.base_delay_s,
        }


def _get_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是数字，当前值：{raw!r}") from exc


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数，当前值：{raw!r}") from exc


def load_config(env_file: Path | None = None) -> Config:
    """从 .env / 环境变量加载配置。

    env_file 参数主要供单元测试注入；生产路径默认读取仓库根的 .env。
    """
    if load_dotenv is not None:
        load_dotenv(env_file or (ROOT / ".env"))

    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise ConfigError(
            "未配置 OPENAI_API_KEY。请执行 `cp .env.example .env` 并填入密钥；"
            "未配置时程序会直接退出，不会返回模拟答案。"
        )

    base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
    model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()
    if not model:
        raise ConfigError("OPENAI_MODEL 不能为空；报告中需记录实际使用的模型名与版本。")

    cfg = Config(
        api_key=api_key,
        base_url=base_url,
        model=model,
        max_rounds=_get_int("AGENT_MAX_ROUNDS", 4),
        timeout_s=_get_float("AGENT_TIMEOUT_S", 20.0),
        max_retries=_get_int("AGENT_MAX_RETRIES", 2),
        base_delay_s=_get_float("AGENT_BASE_DELAY_S", 0.5),
    )
    if cfg.max_rounds < 1 or cfg.max_retries < 0 or cfg.base_delay_s < 0:
        raise ConfigError("max_rounds / max_retries / base_delay_s 取值非法。")
    return cfg
