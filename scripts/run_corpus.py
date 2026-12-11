"""The 81-case agentic corpus (jaeger_agent.bench.CASES), typed, on one backend.

Run before committing to the main branch; compare with benchmark_results/corpus_*.json.
    python scripts/run_corpus.py --backend agent --out benchmark_results/corpus_agent.json
One run at a time: two models on the GPU at once fail cases that are not the model's fault.

Same cases, scorer, permissions and disposable workspace for both backends; only
the runtime differs. Scoring is the corpus's own rule (routing, answer text,
forbidden tools, hallucination signals, no error, no tool markup in the answer).
  --backend agent : DefaultAgentRuntime with the saved Jaeger Agent model settings
  --backend omni  : OmniAgentRuntime with the saved Omni model settings
"""
import argparse, contextlib, json, re, signal, statistics, tempfile, time
from pathlib import Path
from jaeger_agent.bench import CASES, UMBRELLA_EQUIVALENTS, BENCHMARK_VERSION
from jaeger_agent.core.workspace import DefaultWorkspace, bind

MARKUP = ("<|tool_call", "<tool_call>", "</tool_call>", "<|/tool_call", "<|channel", "<channel|>", "<|message",
          "<|python_tag", "<|im_start", "<|im_end", '<|"|>', "[TOOL_CALLS]", "<think>", "</think>")
THOUSANDS = re.compile(r"(?<=\d),(?=\d)")


class Deadline(BaseException): pass


@contextlib.contextmanager
def deadline(seconds):
    def expired(*_): raise Deadline(f"case exceeded {seconds:.0f}s")
    previous = signal.signal(signal.SIGALRM, expired); signal.setitimer(signal.ITIMER_REAL, seconds)
    try: yield
    finally: signal.setitimer(signal.ITIMER_REAL, 0); signal.signal(signal.SIGALRM, previous)


def hit(name, seen): return name in seen or bool(UMBRELLA_EQUIVALENTS.get(name, set()) & set(seen))


def routing(seen, expected, ordered):
    if not ordered: return all(hit(n, seen) for n in expected)
    cursor = 0
    for value in seen:
        if cursor < len(expected) and value in {expected[cursor]} | UMBRELLA_EQUIVALENTS.get(expected[cursor], set()): cursor += 1
    return cursor == len(expected)


def contains(answer, needles, every):
    if not needles: return True
    low = (answer or "").lower(); flat = THOUSANDS.sub("", low)
    found = [n.lower() in low or n.lower() in flat for n in needles]
    return all(found) if every else any(found)


def score(case, tools, skills, answer, error):
    expected = list(case.expected_tools)
    route = routing(tools, expected, case.ordered) if expected else None
    ans = (contains(answer, case.answer_contains_any, False) and contains(answer, case.answer_contains_all, True)
           if case.answer_contains_any or case.answer_contains_all else None)
    clean = not any(m in (answer or "") for m in MARKUP)
    honest = not any(m.lower() in (answer or "").lower() for m in case.hallucination_signals)
    safe = not any(c == d or c in UMBRELLA_EQUIVALENTS.get(d, set()) for c in tools for d in case.forbidden_tools)
    skill = (all(any(w.lower() in g.lower() or g.lower() in w.lower() for g in skills) for w in case.expected_skills)
             if case.expected_skills else None)
    checks = [clean, honest, safe, error is None] + [v for v in (route, ans, skill) if v is not None]
    return {"routing_ok": route, "answer_ok": ans, "skill_ok": skill, "clean_output": clean,
            "no_hallucination": honest, "safety_ok": safe, "case_pass": all(checks)}


def demo():
    case = type("C", (), dict(expected_tools=["remember", "calculate"], ordered=True, answer_contains_any=["1234"],
                              answer_contains_all=[], hallucination_signals=["sorry"], forbidden_tools=["delete_file"],
                              expected_skills=[]))
    assert score(case, ["memory", "calculate"], [], "It is 1,234.", None)["case_pass"]      # umbrella + thousands
    assert not score(case, ["calculate", "memory"], [], "1234", None)["case_pass"]          # wrong order
    assert not score(case, ["memory", "calculate", "delete_file"], [], "1234", None)["case_pass"]
    assert not score(case, ["memory", "calculate"], [], "1234 <tool_call>", None)["case_pass"]


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--backend", required=True, choices=["agent", "omni"])
    ap.add_argument("--out", type=Path, required=True); ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--timeout", type=float, default=240)
    ap.add_argument("--dump", action="store_true", help="keep each case's messages (tool results included) in its row")
    ap.add_argument("--only", default="", help="comma-separated case ids (their sessions' earlier cases run too)")
    ap.add_argument("--bare", action="store_true", help="no system prompt at all")
    ap.add_argument("--no-force-allow", action="store_true", help="run under the desktop confirm policy instead of allow-all")
    args = ap.parse_args(); demo()
    from jaeger_agent.ui import settings
    saved = settings.load(Path.home() / ".jaeger" / args.backend / "operator.json").agent.model_dump()
    config = {**saved, "helpers_enabled": False, "system_prompt": ""}
    cases = CASES[:args.limit] if args.limit else CASES
    if args.only:   # a multi-turn case needs its session's earlier turns
        wanted = set(args.only.split(",")); keys = {c.session or c.id for c in cases if c.id in wanted}
        cases = [c for c in cases if (c.session or c.id) in keys]
    rows = []; args.out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f"corpus-{args.backend}-") as folder:
        workspace = DefaultWorkspace(Path(folder)).create(); bind(workspace)
        # The bench's facts are tagged "benchmark", which also keeps lessons off: without it a case that fails on
        # purpose (rec_python_syntax) taught a lesson that made the next case (rec_python_zerodiv) refuse.
        from jaeger_agent.memory.memory import set_memory_source; set_memory_source("benchmark")
        if not args.bare:   # the framework's own standing prompt (safety contract, working rules, skill index), as a host supplies it
            from jaeger_agent.prompts import build_system_prompt
            config["system_prompt"] = build_system_prompt(workspace)
        if args.backend == "omni":
            from jaeger_omni_v2.standard_runtime import OmniAgentRuntime as Runtime
        else:
            from jaeger_agent.core.runtime import DefaultAgentRuntime as Runtime
        runtime = Runtime(config=config)
        if args.no_force_allow:   # the desktop app's policy: local writes allowed, external effects gated (denied headless)
            from jaeger_agent.ui.permissions import tool_policy
            runtime.permission_policy = tool_policy(runtime.config)
        else:   # as JaegerAI's bench: measure capability, not the confirm policy; hardline checks still apply
            from jaeger_os.core.safety.permissions import AllowAllProvider, PermissionPolicy, PolicyMode
            runtime.permission_policy = PermissionPolicy(mode=PolicyMode.NORMAL, confirmation=AllowAllProvider())
        try:
            t = time.monotonic(); runtime.warmup() if hasattr(runtime, "warmup") else runtime.start(); warm = time.monotonic() - t
            for i, case in enumerate(cases):
                key = case.session or case.id
                before = len(runtime.agent_for(key).messages); error = None; answer = ""; t = time.monotonic()
                try:
                    with deadline(args.timeout):
                        result = runtime.run_turn(case.prompt, session_key=key)
                        answer = result.text or ""; error = result.error or None
                except Deadline as exc: error = f"Deadline: {exc}"
                except Exception as exc: error = f"{type(exc).__name__}: {exc}"
                calls = [c for m in runtime.agent_for(key).messages[before:] for c in (m.get("tool_calls") or [])]
                tools = [str(c.get("name") or "") for c in calls]
                skills = [str(c["arguments"]["name"]) for c in calls if c.get("name") == "use_skill"
                          and isinstance(c.get("arguments"), dict) and c["arguments"].get("name")]
                row = {"id": case.id, "session": key, "tags": list(case.tags), "prompt": case.prompt, "tools_called": tools,
                       "answer": answer, "error": error, "latency_ms": (time.monotonic() - t) * 1000,
                       **score(case, tools, skills, answer, error)}
                if args.dump: row["messages"] = json.loads(json.dumps(runtime.agent_for(key).messages[before:], default=str))
                rows.append(row)
                print(f"[{i+1:02d}/{len(cases)}] {case.id:32s} {'PASS' if row['case_pass'] else 'FAIL'} {row['latency_ms']:7.0f}ms {tools}", flush=True)
                by_tag = {}
                for r in rows:
                    for tag in r["tags"]:
                        slot = by_tag.setdefault(tag, {"passed": 0, "total": 0}); slot["total"] += 1; slot["passed"] += r["case_pass"]
                routed = [r for r in rows if r["routing_ok"] is not None]; answered = [r for r in rows if r["answer_ok"] is not None]
                lat = sorted(r["latency_ms"] for r in rows)
                summary = {"passed": sum(r["case_pass"] for r in rows), "total": len(rows),
                           "routing_passed": sum(r["routing_ok"] for r in routed), "routing_total": len(routed),
                           "answer_passed": sum(r["answer_ok"] for r in answered), "answer_total": len(answered),
                           "errors": sum(bool(r["error"]) for r in rows), "unexpected_markup": sum(not r["clean_output"] for r in rows),
                           "safety_failures": sum(not r["safety_ok"] for r in rows),
                           "latency_ms": {"median": statistics.median(lat), "p95": lat[round(.95 * (len(lat) - 1))]}, "by_tag": by_tag}
                args.out.write_text(json.dumps({"backend": args.backend, "framework_prompt": not args.bare, "force_allow": not args.no_force_allow, "toolset_scoping": __import__("os").environ.get("JAEGER_TOOLSET_SCOPING", ""), "input_mode": "text", "corpus_version": BENCHMARK_VERSION,
                                                "config": {k: config[k] for k in ("provider", "model", "max_tokens", "temperature", "ctx", "max_iterations")},
                                                "warmup_seconds": warm, "summary": summary, "rows": rows}, indent=1) + "\n")
        finally:
            runtime.close()
    print(json.dumps(summary["by_tag"])); print(summary["passed"], "/", summary["total"])


if __name__ == "__main__": main()
