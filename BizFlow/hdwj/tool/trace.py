# BizFlow 智能业务协作平台
# LangSmith 采样白名单
#
# LANGSMITH_TRACING 是进程级全局开关，没法按接口或用户区分。
# 这里用 langsmith 的 tracing_context 在单个请求内部临时开关：
#   - 高风险链路（Agent / 人工审核）默认全采，排错必须看到全貌
#   - 其他请求只有 TRACE_USER_IDS 里的用户才采
#   - 简单高频链路（RAG 问答）显式关闭，避免数据量和费用失控
#
# 不同 langsmith 版本对 tracing_context 的导出位置不一致，
# 导入失败时降级为空上下文，保证业务链路绝不因为 trace 配置挂掉。

import logging
import os
from contextlib import contextmanager

logger = logging.getLogger(__name__)

try:
    from langsmith import tracing_context as _tracing_context
except ImportError:
    try:
        from langsmith.run_helpers import tracing_context as _tracing_context
    except ImportError:

        @contextmanager
        def _tracing_context(*args, **kwargs):
            yield

        logger.info("langsmith 不支持 tracing_context，采样白名单降级为空操作")


# 这些接口出了问题要追溯完整过程，默认全部上报
HIGH_RISK_ENDPOINTS = {"agent", "approval"}


def _parse_ids(raw: str) -> set[int]:
    ids: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


# .env 里配置：TRACE_USER_IDS=1,2
TRACE_USER_IDS = _parse_ids(os.getenv("TRACE_USER_IDS", ""))


def _as_int(value) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def should_trace(user_id, endpoint: str = "agent") -> bool:
    """高风险链路全采；其他请求只采白名单用户。"""
    if endpoint in HIGH_RISK_ENDPOINTS:
        return True
    uid = _as_int(user_id)
    return uid is not None and uid in TRACE_USER_IDS


@contextmanager
def trace_scope(enabled: bool):
    """返回一个可直接 with 的上下文；进入/退出失败都不影响业务流程。"""
    cm = None
    try:
        cm = _tracing_context(enabled=enabled)
        cm.__enter__()
    except Exception as e:
        logger.debug("进入 trace 上下文失败，本轮跳过 trace: %s", e)
        cm = None

    try:
        yield
    finally:
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception as e:
                logger.debug("退出 trace 上下文失败: %s", e)