
from pydantic import BaseModel, Field

class SignInRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=20)
    password: str = Field(..., min_length=3, max_length=20)

class SignUpRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=20)
    password: str = Field(..., min_length=3, max_length=20)
    employee_ID: int

    position: str = Field(..., min_length=1, max_length=30)  # 建议加上长度限制
    # 员工的工作职务（前端/后端/测试/销售/宣传等），AI 自动分配任务时按它匹配；
    # 董事长注册走 /sign_up_yz，不填该字段，所以这里给默认空串
    work: str = Field(default="", max_length=200)