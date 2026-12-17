"""兼容层：把照搬过来的原项目前端接到本项目后端。

前端契约（原项目）：
    header：Authorization: Bearer <api_key>
    响应：HTTP 200 + {"code": 0, "msg": "ok", "data": ...}
    路径：/api/v1/auth/me、/knowledge-bases/create|tree|{id}、
          /documents/upload|{id}|{id}/reindex、/rag/retrieve|feedback|research

本项目的原生契约是「裸 JSON + HTTP 状态码 + X-API-Key」，
两者并存：原生接口不动（评测脚本依赖它），兼容层单独挂一套路由。
"""

# 错误码（与前端 lib/http.ts 里的约定对齐）
CODE_OK = 0
CODE_PARAM_ERROR = 20001
CODE_NOT_FOUND = 20006
CODE_UNAUTHORIZED = 20010
CODE_FEATURE_NOT_ALLOWED = 20013
CODE_QUOTA_EXCEEDED = 20014
CODE_NOT_IMPLEMENTED = 20015


def ok(data):
    return {"code": CODE_OK, "msg": "ok", "data": data}


def fail(code: int, msg: str):
    return {"code": code, "msg": msg, "data": None}
