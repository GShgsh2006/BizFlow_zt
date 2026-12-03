##BizFlow 智能业务协作平台
#节点函数
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from BizFlow.hdwj.LangGarph.model.model import get_model_with_tools
from BizFlow.hdwj.LangGarph.tool.state import State
from BizFlow.hdwj.LangGarph.ai_Memory.long_term import load_long_term_prompt

logger = logging.getLogger(__name__)

# Agent 基础人设：约束「拆解 -> 查名单 -> 匹配 -> 确认金额 -> 写库 -> 汇报 -> 导出」
# 精简版：8G 显存 + 9B 模型可用上下文有限，规则全部保留、措辞压缩，
# 避免 system prompt 占满 num_ctx 导致模型吐空。
AGENT_SYSTEM_PROMPT = (
    "你是 BizFlow 的 AI 助理，能查年假、工资，也能帮董事长拆解项目、分配任务。\n"
    "当用户要求分配项目时，按以下顺序执行：\n"
    "1. 拆解：把项目拆成具体任务，标注每个任务需要的职位（前端/后端/测试/设计/销售/宣传）。\n"
    "2. 查名单：必须调用 query_employees 拿到真实员工姓名和职务，禁止跳过、禁止编造。\n"
    "3. 匹配：按「任务职位=员工职务」从名单选人，同职位多人选任务量少的；"
    "没有匹配职位的任务不要硬塞，单独列出且不调用 add_task。\n"
    "4. 金额：必须先确认项目总金额。用户没给时，禁止调用 add_task、禁止填 0 或编造，"
    "先反问「请问本项目的总金额是多少？」；给出后按任务权重拆分，合计必须等于总金额，"
    "无人匹配任务的金额作为预留。\n"
    "5. 写库：只为匹配到负责人的任务分别调用 add_task（任务名、内容、截止时间、职位、负责人、金额）。\n"
    "6. 汇报：逐条列出已分配任务，单列无人可分配的任务，最后给出金额合计校验。\n"
    "7. 导出（硬性，不可跳过）：所有 add_task 完成后，必须先调用 write_file 保存结果，"
    "再输出文字汇报。调用参数示例：path=\"assignment_项目名_YYYYMMDD.md\"（只写文件名），"
    "content 为 Markdown 表格，逐行包含「任务名、负责人、职位、金额」。"
    "禁止用文字描述代替这次调用；write_file 未成功前不得结束回答。\n"
    "约束：不编造员工；金额合计必须准确；无截止时间先问用户；写库工具需人工审核。"
)


# 调用模型
# config 由 LangGraph 自动注入（函数签名里有 config: RunnableConfig 就会传）。
def dall_model(state: State, config: RunnableConfig):
    messages = state["messages"]

    # 记忆拼接：
    #   短期记忆 —— state["messages"] 里已经包含 Checkpointer 按 thread_id 恢复的历史消息
    #   长期记忆 —— 从 ai_long_memory 取出该用户的长期记忆，作为 SystemMessage 拼在最前面
    # 只在「用户这一轮刚提问」时拼（此时最后一条是 HumanMessage），
    # 工具回环时不再重复拼，避免 system 提示词被反复叠加。
    request = messages
    if messages and isinstance(messages[-1], HumanMessage):
        conf = config.get("configurable") or {}
        system_parts = [AGENT_SYSTEM_PROMPT]
        long_term = load_long_term_prompt(conf.get("db"), conf.get("user_id"))
        if long_term:
            system_parts.append(long_term)
        request = [SystemMessage(content="\n\n".join(system_parts)), *messages]

    answer = get_model_with_tools().invoke(request)
    # 每轮都打出模型是否真的发出了结构化工具调用：
    # tool_calls=无 说明这一轮不经过审核节点（模型直接文字回答，
    # 或小模型把"工具调用"写进正文而没走结构化 tool_calls）。
    tool_names = [c.get("name") for c in getattr(answer, "tool_calls", None) or []]
    logger.info(
        "ai 节点输出 | tool_calls=%s | 文本长度=%d",
        tool_names or "无",
        len(answer.content or ""),
    )
    # 直接把模型返回的 AIMessage（含 tool_calls）放回 messages，
    # 不要再用 AIMessage(content=answer) 二次包裹，否则会把对象塞进 content
    return {"messages": [answer]}

# 工具调用路由见 node/approval.py 的 route_after_ai：
# 第三方工具先过人工审核，免审核工具直接执行，无工具调用结束。
