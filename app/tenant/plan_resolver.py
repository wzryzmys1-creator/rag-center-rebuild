"""把租户身上的 plan 字符串解析成可用的套餐上下文。

unknown 的 plan（比如以后加了新值但代码没跟上）一律按 free 处理：
宁可让用户少用点，也不能因为一个脏字符串把权限放大。
"""

from dataclasses import dataclass

from app.models.tenant import Tenant
from app.tenant.plan_presets import PLAN_PRESETS, VALID_PLANS, PlanFeatures, PlanLimits


@dataclass(frozen=True, slots=True)
class PlanContext:
    plan: str
    features: PlanFeatures
    limits: PlanLimits


class PlanResolver:
    @staticmethod
    def resolve_plan(tenant: Tenant) -> PlanContext:
        plan = tenant.plan if tenant.plan in VALID_PLANS else "free"
        preset = PLAN_PRESETS[plan]
        return PlanContext(plan=plan, features=preset.features, limits=preset.limits)
