"""
Telemetry Compatibility Facade.
Re-exports modularized analytics, logs_query, monitor_service, and playground services
so existing callers keep working seamlessly without a 1,259-line monolith.
"""

from app.core.analytics import (
    _build_skills_list,
    _calc_model_cost,
    _channel_type_to_provider,
    _compute_model_tier,
    get_live_metrics,
    get_model_detail,
    get_provider_detail,
    get_usage_analytics,
)
from app.core.logs_query import (
    get_errors_paginated,
    get_logs_paginated,
    get_recent_errors,
    get_request_trace,
    get_routing_logs,
)
from app.core.monitor_service import get_live_monitor
from app.core.playground import test_model_chat

__all__ = [
    "_build_skills_list",
    "_calc_model_cost",
    "_channel_type_to_provider",
    "_compute_model_tier",
    "get_errors_paginated",
    "get_live_metrics",
    "get_live_monitor",
    "get_logs_paginated",
    "get_model_detail",
    "get_provider_detail",
    "get_recent_errors",
    "get_request_trace",
    "get_routing_logs",
    "get_usage_analytics",
    "test_model_chat",
]
