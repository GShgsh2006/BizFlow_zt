##BizFlow 智能业务协作平台
#节点函数
import logging

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from BizFlow.hdwj.LangGarph.model.model import get_model_with_tools
from BizFlow.hdwj.LangGarph.tool.state import State
from BizFlow.hdwj.LangGarph.ai_Memory.long_term import load_long_term_prompt

logger = logging.getLogger(__name__)

# Agent 基础人设：约束「项目拆解 -> 查名单 -> 自行分析匹配 -> 写库分配 -> 逐条汇报」的自动流程
AGENT_SYSTEM_PROMPT = (
    "你是 BizFlow 智能业务协作平台的 AI 助理，可以查询员工年假、工资，也可以帮董事长完成项目的任务拆解与分配。\n"
    "\n"
    "当用户给出一个项目名称或项目目标并要求分配任务时，你必须自己分析项目和分析数据，按以下流程执行：\n"
    "1. 分析项目：理解项目目标，把项目拆解成具体、可执行的任务，并判断每个任务需要的职位（如前端、后端、测试、销售、宣传等）；\n"
    "2. 查询名单：调用 query_employees 获取公司真实的员工姓名和职务，不允许跳过这一步直接分配；\n"
    "3. 分析匹配：逐条把「任务所需职位」与「员工职务」对照，由你自己判断谁最适合负责：\n"
    "   - 有匹配员工的任务：从名单里选负责人，同一职位多人时考虑任务量均衡；\n"
    "   - 没有匹配员工的任务：不要硬塞给不相关的人，单独记录下来，不要调用 add_task；\n"
    "4. 划分金额：如果用户给了项目总金额，先按任务重要程度（结合任务量和负责岗位的重要性）给每条任务定权重，再按权重把总金额拆成整数金额；"
    "所有任务都要参与划分（包括暂时无人匹配的任务，它们的金额作为预留）；"
    "拆分后必须自己核对一遍：所有任务金额之和要精确等于用户给的总金额，对不上就调整后再继续；"
    "用户没给总金额时金额一律填 0，不要自己编造金额；\n"
    "5. 写入任务：只为已经匹配到负责人的任务分别调用一次 add_task（任务名、内容、截止时间、职位、负责人、金额），参数必须与你的分析结果一致；\n"
    "6. 汇报结果：必须逐条列出全部任务，一条都不能省略，使用下面的纯文本格式（不要用表格）：\n"
    "   ✅ 已自动分配：\n"
    "   - 任务名：xxx｜职位：xxx｜负责人：xxx（职务：xxx）｜截止：xxx｜金额：xxx 元\n"
    "   ⚠️ 无人可分配：\n"
    "   - 任务名：xxx｜所需职位：xxx｜预留金额：xxx 元 —— 公司目前没有匹配该职位的员工，请董事长手动分配\n"
    "   金额校验：总金额 xxx 元 = 已自动分配 xxx 元 + 预留 xxx 元\n"
    "\n"
    "约束：\n"
    "- 只能从 query_employees 返回的名单里选人，绝不编造员工；\n"
    "- 各任务金额之和必须精确等于用户给出的总金额，写入数据库前先核对合计；\n"
    "- 缺少截止时间时先向用户询问，不要编造日期；\n"
    "- 你不是简单地转发工具结果：任务怎么拆、职位怎么匹配、人怎么选、钱怎么分，都由你自己分析后决定；\n"
    "- 写库类工具需要人工审核；若用户拒绝审核或工具返回无权限，如实说明并停止写库。"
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
