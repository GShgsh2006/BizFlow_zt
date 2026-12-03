#工具类实现员工信息查询
from datetime import datetime

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from BizFlow.shujuku.user import yynj
from BizFlow.hdwj.Exception.exceptions import hdwjException
@tool
def yyxx(name:str,config:RunnableConfig):
    """根据员工姓名查询其年假剩余天数。"""
    db = config["configurable"]["db"]
    token_zw = config["configurable"]["token_zw"]
    token_id = config["configurable"]["token_id"]
    if token_zw == "董事长":
        nj=db.query(yynj.days).filter(yynj.name==name).scalar()
        if nj is not None:
            return f"{name} 的年假剩余天数为 {nj} 天"
        return f"数据库中没有 {name} 的年假记录"
    else:
        name_id = db.query(yynj.name).filter(yynj.id == token_id).scalar()
        if name_id!=name:
            raise hdwjException(500,"你只能访问自己的数据，无权访问别人的数据")
        else:
            nj = db.query(yynj.days).filter(yynj.id==token_id).scalar()
            if nj is not None:
                return f"{name} 的年假剩余天数为 {nj} 天"
            return f"数据库中没有 {name} 的年假记录"

##工具类实现员工工资查询
from BizFlow.shujuku.user import users,task,notice
from fastapi import HTTPException

@tool
def salary(ids:int,config:RunnableConfig):
    """根据员工 id 查询其已完成任务的工资总额。"""
    db = config["configurable"]["db"]
    token_zw=config["configurable"]["token_zw"]
    token_id=config["configurable"]["token_id"]
    if token_zw=="董事长":
        name=db.query(users.name).filter(users.id == ids).scalar()
        if name:
            renwu=db.query(task).filter(task.assignee_id == ids,task.status=="已完成").all()
            Salary=sum([i.amount for i in renwu])
            return f"{name} 的工资总额为 {Salary} 元"
        else:
            raise hdwjException(404,"数据库中找不到名字请重新输入")
    else:
        if token_id!=ids:
            return "你只能查询你自己的工资，无权查看别人的工资!"
        else:
            name = db.query(users.name).filter(users.id == ids).scalar()
            if name:
                renwu = db.query(task).filter(task.assignee_id == ids, task.status == "已完成").all()
                Salary = sum([i.amount for i in renwu])
                return f"{name} 的工资总额为 {Salary} 元"
            else:
                raise hdwjException(404, "数据库中找不到名字请重新输入")



@tool
def distribute(rename:str,rwname:str,tasks:str,time:str,amount:int,config:RunnableConfig):
    """把任务分配给指定员工：rename 员工姓名，rwname 任务名，tasks 任务内容，time 截止时间，amount 金额。"""
    db = config["configurable"]["db"]
    token_zw = config["configurable"]["token_zw"]
    if token_zw == "董事长":
        uid = db.query(users.id).filter(users.name==rename).scalar()
        if uid:
            new_task = task(
                name=rwname,
                Deadline=time,
                content=tasks,
                assignor="董事长",
                assignee_id=uid,
                status="未完成",
                amount=amount
            )
            db.add(new_task)
            db.commit()
            return f"已把任务「{rwname}」分配给 {rename}"
        else:
            raise hdwjException(
                404,
                "数据库中没有此人物"
            )
    else:
        raise hdwjException(500,"你无权使用这个能力")
#工具类实现员工名单与职务查询
#AI 拆解项目后先查这份名单，按「任务职位 = 员工职务」匹配负责人，再调用 add_task 写库。
@tool
def query_employees(config: RunnableConfig, work: str = ""):
    """查询公司全部员工的姓名、工号和职务（如前端、后端、测试、销售、宣传）。
    work 可选：按职务关键字过滤，如传「前端」只返回前端员工。
    拆分项目、分配任务前必须先调用本工具拿到真实名单，只能从名单里选负责人，不要编造员工。
    """
    db = config["configurable"]["db"]
    query = db.query(users.id, users.name, users.employee_ID, users.position, users.work)
    if work:
        query = query.filter(users.work.contains(work))
    rows = query.all()
    if not rows:
        return f"没有职务包含「{work}」的员工" if work else "数据库里还没有任何员工"
    lines = [f"共 {len(rows)} 名员工（姓名 | 工号 | 职位 | 职务）："]
    for _uid, name, employee_id, position, work_ in rows:
        lines.append(f"- {name} | {employee_id} | {position} | {work_ or '未填写'}")
    return "\n".join(lines)


#工具类实现任务写入（项目拆解后的自动分配）
_DEADLINE_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d")


def _parse_deadline(text: str) -> datetime:
    value = (text or "").strip()
    for fmt in _DEADLINE_FORMATS:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise hdwjException(400, f"截止时间「{text}」格式不对，请用 YYYY-MM-DD 或 YYYY-MM-DD HH:MM")


@tool
def add_task(
    config: RunnableConfig,
    assignee: str,
    position: str,
    task_name: str,
    content: str,
    deadline: str,
    amount: int,
):
    """把一条任务写入数据库并分配给指定员工（用于项目拆解后的自动分配）。
    assignee：员工姓名，必须先用 query_employees 确认名单里有这个人，且其职务必须与任务职位匹配；
    position：任务所需职位，如前端/后端/测试/销售/宣传；
    task_name：任务名称；content：任务内容；
    deadline：截止时间，格式 YYYY-MM-DD 或 YYYY-MM-DD HH:MM；
    amount：任务金额（元），必填。用户未给出项目总金额时不要调用本工具，先向用户询问金额。
    没有职务匹配的员工时不要调用本工具，把该任务单独汇报给董事长手动分配。
    """
    db = config["configurable"]["db"]
    token_zw = config["configurable"]["token_zw"]
    token_id = config["configurable"]["token_id"]
    if token_zw != "董事长":
        raise hdwjException(403, "只有董事长可以分配任务，你无权使用这个能力")

    row = db.query(users.id, users.work).filter(users.name == assignee).first()
    if row is None:
        raise hdwjException(
            404, f"数据库里没有员工「{assignee}」，请先调用 query_employees 查询真实名单"
        )
    assignee_id, yg_work = row[0], row[1]

    # 无人匹配的任务不允许硬分配给不相关的人：拒绝写入，由 AI 单独汇报、董事长手动发放
    if not yg_work or (position not in yg_work and yg_work not in position):
        raise hdwjException(
            400,
            f"{assignee} 的职务是「{yg_work or '未填写'}」，与任务职位「{position}」不匹配；"
            "请换一位职务匹配的员工，或把该任务单独列出并提示董事长手动分配",
        )

    deadline_dt = _parse_deadline(deadline)
    operator = db.query(users.name).filter(users.id == token_id).scalar() or token_zw

    new_task = task(
        name=task_name,
        Deadline=deadline_dt,
        content=content,
        assignor=operator,
        assignee_id=assignee_id,
        status="未完成",
        amount=amount,
        position=position,
    )
    # 与人工分配接口（function/crud_function.py 的 add_gly）一致：分配时给接收人写一条未读通知
    new_notice = notice(
        name_id=str(assignee_id),
        name=task_name,
        assignee=assignee,
        Read="未读",
    )
    try:
        db.add(new_task)
        db.add(new_notice)
        db.commit()
    except Exception:
        db.rollback()
        raise hdwjException(500, "任务保存失败，请稍后重试")

    return (
        f"已把任务「{task_name}」（职位：{position}）分配给 {assignee}，"
        f"截止 {deadline_dt:%Y-%m-%d %H:%M}，金额 {amount} 元"
    )


tools = [
    salary, yyxx, distribute, query_employees, add_task
]


def register_extra_tools(extra: list) -> list:
    """把外部工具（如 MCP 工具）追加进 tools，返回真正新增的工具。

    图首次编译前调用即可；重名工具会被跳过，避免覆盖内部同名实现。
    """
    existing = {t.name for t in tools}
    added = [t for t in extra if getattr(t, "name", "") not in existing]
    tools.extend(added)
    return added
