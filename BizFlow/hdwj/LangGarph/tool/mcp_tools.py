##BizFlow 智能业务协作平台
#MCP 工具接入：启动本地 filesystem MCP server，把它的工具并入 Agent 工具列表
#
# 做什么：
#   AI 完成项目拆解与任务分配后，调用 write_file 把「分配表 + 缺口表」写入
#   tmp/agent_output/ 下的文件，董事长可直接查看归档。
#
# 为什么不自己写文件工具：
#   MCP 是标准协议，server 独立进程运行、只被赋予一个可写目录，
#   权限边界比在业务代码里直接 open() 更清晰，也便于以后换成别的 server。
#
# 生命周期：
#   init_mcp_tools() 在 app.py 的 lifespan 里 await 一次；
#   之后 register_extra_tools() 把工具追加进 tools，图首次编译时就会包含它们。
from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

# 项目根目录：BizFlow_zt
_ROOT = Path(__file__).resolve().parents[4]

# 只允许 MCP server 读写这个目录（目录不存在时自动创建）
OUTPUT_DIR = _ROOT / "tmp" / "agent_output"

# 已经下载到本地的 filesystem server 入口（不依赖 npx 联网下载）
_MCP_SERVER = (
    _ROOT
    / "tools"
    / "mcp-filesystem"
    / "node_modules"
    / "@modelcontextprotocol"
    / "server-filesystem"
    / "dist"
    / "index.js"
)

# 加载后的 MCP 工具（LangChain StructuredTool），供 register_extra_tools 合并
_mcp_tools: list = []


async def init_mcp_tools() -> list:
    """启动本地 MCP server 并取回工具列表。

    失败只记日志并返回空列表，绝不影响主流程启动。
    """
    global _mcp_tools
    if _mcp_tools:
        return _mcp_tools

    try:
        from langchain_mcp_adapters.client import MultiServerMCPClient
    except Exception as e:  # 没装适配器时优雅降级
        logger.warning("langchain-mcp-adapters 不可用，跳过 MCP 工具接入：%s", e)
        return []

    if not _MCP_SERVER.exists():
        logger.warning("未找到 filesystem MCP server 入口，已跳过：%s", _MCP_SERVER)
        return []

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    client = MultiServerMCPClient(
        {
            "filesystem": {
                "command": "node",
                "args": [str(_MCP_SERVER), str(OUTPUT_DIR)],
                "transport": "stdio",
            }
        }
    )

    try:
        # 只保留 write_file：工具 schema 本身占上下文，8G 显卡下每个多余工具
        # 都会挤占模型可用窗口；读/建目录等能力当前流程用不到。
        allowed = {"write_file"}
        _mcp_tools = [t for t in await client.get_tools() if t.name in allowed]
        logger.info("MCP 工具已加载：%s", [t.name for t in _mcp_tools])
    except Exception as e:
        logger.warning("MCP 工具加载失败（不影响主流程）：%s", e)
        _mcp_tools = []

    return _mcp_tools


async def write_text(filename: str, content: str) -> str:
    """通过已加载的 MCP write_file 工具写文件（供兜底导出使用）。"""
    from BizFlow.hdwj.LangGarph.tool.tools import tools

    wf = next((t for t in tools if t.name == "write_file"), None)
    if wf is None:
        raise RuntimeError("MCP write_file 工具未加载")
    return str(await wf.ainvoke({"path": filename, "content": content}))
