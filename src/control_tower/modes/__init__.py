"""控制塔核心协作模式套件（Core Modes：Router / Plan / Goal / Boost / Teamwork）。"""

from .boost_mode import (
    list_boosts,
    record_fix,
    record_reproduce,
    record_review,
    record_root_cause,
    show_boost,
    start_boost,
)
from .goal_mode import (
    check_goal,
    list_goals,
    run_goal,
    set_goal,
    show_goal,
    stop_goal,
)
from .plan_mode import (
    answer_grill,
    approve_plan,
    draft_plan,
    execute_plan,
    grill,
    list_plans,
    show_plan,
)
from .router import MODES_MATRIX, list_modes, recommend_mode
from .teamwork_mode import (
    create_teamwork,
    list_teamwork,
    show_teamwork,
    signoff_phase,
    submit_phase,
)

__all__ = [
    "MODES_MATRIX",
    "answer_grill",
    "approve_plan",
    "check_goal",
    "create_teamwork",
    "draft_plan",
    "execute_plan",
    "grill",
    "list_boosts",
    "list_goals",
    "list_modes",
    "list_plans",
    "list_teamwork",
    "recommend_mode",
    "record_fix",
    "record_reproduce",
    "record_review",
    "record_root_cause",
    "run_goal",
    "set_goal",
    "show_boost",
    "show_goal",
    "show_plan",
    "show_teamwork",
    "signoff_phase",
    "start_boost",
    "stop_goal",
    "submit_phase",
]
