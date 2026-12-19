from __future__ import annotations

import json
import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..benchmarks import task_meta
from ..config import get_settings
from ..models import Run, RunJudgement
from ..providers.base import ChatRequest, Message, ProviderError
from ..providers.registry import ProviderRegistry
from ..serializers import judgement_to_dict

logger = logging.getLogger(__name__)

JUDGE_SYSTEM_PROMPT = """You are an independent, strict code-review judge for an automated software engineering agent.
You receive: the issue description, the agent's final answer, the automated verification result, and the code diff.
Evaluate the solution and return ONLY a JSON object (no markdown fences, no extra text) with exactly these keys:
{
  "score": <number 0-5 overall>,
  "correctness": <number 0-5>,
  "regression_safety": <number 0-5>,
  "explanation_quality": <number 0-5>,
  "comment": "<short justification, <= 200 characters>"
}
Scores: 5 = fully correct and clean; 3 = partially correct; 0 = wrong or harmful.
Judge the changes themselves, not how confident the agent sounds."""


class JudgeError(Exception):
    pass


def _mock_judgement(run: Run) -> dict[str, Any]:
    passed = bool(run.verification_passed)
    if run.status == "succeeded" and passed:
        score = 4.5
        dims = {"correctness": 5.0, "regression_safety": 4.0, "explanation_quality": 4.0}
        comment = "Mock judge: automated verification passed with a focused change."
    elif run.status == "succeeded" and run.verification_passed is None:
        score = 3.5
        dims = {"correctness": 4.0, "regression_safety": 3.0, "explanation_quality": 3.5}
        comment = "Mock judge: run completed but no deterministic verification was available."
    elif run.status == "cancelled":
        score = 1.0
        dims = {"correctness": 1.0, "regression_safety": 2.0, "explanation_quality": 1.0}
        comment = "Mock judge: run was cancelled before completion."
    else:
        score = 1.5
        dims = {"correctness": 1.0, "regression_safety": 2.0, "explanation_quality": 1.5}
        comment = "Mock judge: automated verification did not pass."
    return {
        "score": score,
        "dimensions": dims,
        "comment": comment,
        "raw": {"mock": True, "judge_provider": "mock"},
    }


def _build_judge_prompt(run: Run, issue: str) -> str:
    result = run.result or {}
    verification = result.get("verification") or result.get("last_verification") or {}
    diff = result.get("diff") or "(no diff captured)"
    final_answer = result.get("final_answer") or "(no final answer)"
    parts = [
        "## Issue",
        str(issue or run.prompt or "")[:4000],
        "\n## Final answer from agent",
        str(final_answer)[:3000],
        "\n## Automated verification",
        f"passed={run.verification_passed}, exit_code={verification.get('exit_code')}, status={run.status}",
        str(verification.get("output") or "")[-1500:],
        "\n## Code diff",
        str(diff)[:6000],
    ]
    return "\n".join(parts)


def _parse_judge_json(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise JudgeError(f"judge response is not JSON: {cleaned[:300]}")
    try:
        data = json.loads(cleaned[start : end + 1])
    except Exception as exc:
        raise JudgeError(f"failed to parse judge JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise JudgeError("judge response JSON must be an object")

    def clamp(value: Any, default: float = 0.0) -> float:
        try:
            return max(0.0, min(5.0, float(value)))
        except (TypeError, ValueError):
            return default

    dims = data.get("dimensions") if isinstance(data.get("dimensions"), dict) else {}
    correctness = clamp(data.get("correctness", dims.get("correctness")), 0.0)
    regression = clamp(
        data.get("regression_safety", data.get("regression_risk", dims.get("regression_safety"))), 0.0
    )
    explanation = clamp(data.get("explanation_quality", dims.get("explanation_quality")), 0.0)
    score_raw = data.get("score")
    if score_raw is None:
        score = round((correctness + regression + explanation) / 3.0, 2)
    else:
        score = clamp(score_raw, 0.0)
    return {
        "score": score,
        "dimensions": {
            "correctness": correctness,
            "regression_safety": regression,
            "explanation_quality": explanation,
        },
        "comment": str(data.get("comment") or "")[:500],
        "raw": data,
    }


async def evaluate_run(
    session_factory: async_sessionmaker[AsyncSession],
    run_id: Any,
    registry: ProviderRegistry,
    *,
    provider_name: str | None = None,
    model: str | None = None,
    events: Any | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    async with session_factory() as session:
        run = (await session.execute(select(Run).where(Run.id == run_id))).scalar_one_or_none()
        if run is None:
            raise JudgeError("run not found")
        if run.status not in ("succeeded", "failed", "cancelled"):
            raise JudgeError(f"run is not finished (status={run.status})")
        provider_key = provider_name or settings.judge_provider or registry.judge_default_name
        profile = registry.get_profile(provider_key)
        judge_model = model or profile.model
        meta = task_meta(run.task_id or "", settings) or {}
        issue = str(meta.get("issue") or run.prompt or "")

        if profile.type == "mock":
            parsed = _mock_judgement(run)
            raw = parsed["raw"]
        else:
            provider = registry.build(provider_key)
            try:
                request = ChatRequest(
                    messages=[
                        Message(role="system", content=JUDGE_SYSTEM_PROMPT),
                        Message(role="user", content=_build_judge_prompt(run, issue)),
                    ],
                    tools=[],
                    model=judge_model,
                    temperature=0.0,
                    max_tokens=800,
                    metadata={"purpose": "judge"},
                )
                response = await provider.chat(request)
                parsed = _parse_judge_json(response.content)
                usage = response.usage.to_dict()
                parsed["raw"]["usage"] = usage
                parsed["raw"]["model"] = response.model or judge_model
                if events is not None:
                    try:
                        await events.record_token_usage(
                            str(run.id),
                            step=run.current_step,
                            provider=provider_key,
                            model=response.model or judge_model,
                            prompt_tokens=response.usage.prompt_tokens,
                            completion_tokens=response.usage.completion_tokens,
                            total_tokens=response.usage.total_tokens,
                            latency_ms=0,
                        )
                    except Exception:
                        logger.debug("failed to record judge token usage", exc_info=True)
            except (ProviderError, JudgeError) as exc:
                raise JudgeError(f"judge call failed: {exc}") from exc
            except Exception as exc:  # noqa: BLE001
                raise JudgeError(f"judge call failed: {type(exc).__name__}: {exc}") from exc
            finally:
                await provider.aclose()
            raw = parsed["raw"]

        row = RunJudgement(
            run_id=run.id,
            layer="llm_judge",
            judge_provider=provider_key,
            judge_model=judge_model,
            score=float(parsed["score"]),
            dimensions=parsed["dimensions"],
            comment=parsed.get("comment"),
            raw=raw,
        )
        session.add(row)
        await session.commit()
        await session.refresh(row)
        return judgement_to_dict(row)
