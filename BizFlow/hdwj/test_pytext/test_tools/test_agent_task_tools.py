# BizFlow/hdwj/test_pytext/test_tools/test_agent_task_tools.py
# AI 项目拆解分配工具测试：不依赖 Ollama / MySQL（SQLite 内存库）

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from BizFlow.shujuku.Management import Base
from BizFlow.shujuku.user import users, task, notice
from BizFlow.hdwj.LangGarph.tool.tools import query_employees, add_task
from BizFlow.hdwj.Exception.exceptions import hdwjException

test_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)


@pytest.fixture()
def db():
    Base.metadata.create_all(bind=test_engine)
    session = TestingSessionLocal()
    session.add_all(
        [
            users(name="张三", password="x", employee_ID=1001, position="员工", work="前端"),
            users(name="李四", password="x", employee_ID=1002, position="员工", work="后端"),
            users(name="王总", password="x", employee_ID=1000, position="董事长", work=""),
        ]
    )
    session.commit()
    yield session
    session.close()
    Base.metadata.drop_all(bind=test_engine)


def _config(db, role="董事长", uid=3):
    return {"configurable": {"db": db, "token_zw": role, "token_id": uid}}


def test_query_employees_lists_names_and_work(db):
    result = query_employees.invoke({}, config=_config(db))
    assert "张三" in result and "前端" in result
    assert "李四" in result and "后端" in result


def test_query_employees_filter_by_work(db):
    result = query_employees.invoke({"work": "前端"}, config=_config(db))
    assert "张三" in result
    assert "李四" not in result


def test_add_task_writes_task_and_notice(db):
    result = add_task.invoke(
        {
            "assignee": "张三",
            "position": "前端",
            "task_name": "官网首页开发",
            "content": "完成首页切图与交互",
            "deadline": "2026-12-31",
            "amount": 500,
        },
        config=_config(db),
    )

    assert "张三" in result
    created = db.query(task).filter(task.name == "官网首页开发").first()
    assert created is not None
    assert created.position == "前端"
    assert created.status == "未完成"
    assert created.assignee_id == 1
    assert created.assignor == "王总"
    assert (
        db.query(notice)
        .filter(notice.name == "官网首页开发", notice.assignee == "张三")
        .count()
        == 1
    )


def test_add_task_rejects_position_mismatch(db):
    with pytest.raises(hdwjException):
        add_task.invoke(
            {
                "assignee": "李四",
                "position": "前端",
                "task_name": "首页交互",
                "content": "改按钮动效",
                "deadline": "2026-12-31",
                "amount": 0,
            },
            config=_config(db),
        )
    assert db.query(task).filter(task.name == "首页交互").count() == 0


def test_add_task_rejects_unknown_assignee(db):
    with pytest.raises(hdwjException):
        add_task.invoke(
            {
                "assignee": "不存在的人",
                "position": "前端",
                "task_name": "t",
                "content": "c",
                "deadline": "2026-12-31",
                "amount": 0,
            },
            config=_config(db),
        )


def test_add_task_requires_chairman(db):
    with pytest.raises(hdwjException):
        add_task.invoke(
            {
                "assignee": "张三",
                "position": "前端",
                "task_name": "t",
                "content": "c",
                "deadline": "2026-12-31",
                "amount": 0,
            },
            config=_config(db, role="员工", uid=1),
        )


def test_add_task_rejects_bad_deadline(db):
    with pytest.raises(hdwjException):
        add_task.invoke(
            {
                "assignee": "张三",
                "position": "前端",
                "task_name": "t",
                "content": "c",
                "deadline": "下周五",
                "amount": 0,
            },
            config=_config(db),
        )
