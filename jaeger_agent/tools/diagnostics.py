"""Model-free health checks shared with the standalone CLI and Settings."""
from jaeger_os.core.tools.tool_registry import register_tool_from_function


def self_check(deep: bool = False) -> dict:
    """Check schemas, skills and dependencies without invoking a model or host app.

    The legacy deep argument is accepted but never recursively starts live turns.
    """
    from jaeger_agent.core.selfcheck import run
    result = run().to_dict()
    result.update(deep=False, passed=sum(c["ok"] for c in result["checks"]), total=len(result["checks"]))
    if deep:
        result["note"] = "Model-free checks completed. Launch live benchmarks separately; no recursive model turn was started."
    return result


@register_tool_from_function(name="self_check", side_effect="read")
def _t_self_check(deep: bool = False) -> dict:
    """Run model-free health checks. Deep live benchmarks are separate; this never starts another agent."""
    return self_check(deep)
