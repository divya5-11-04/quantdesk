"""
Orchestrator — the agent that plans and drives the research workflow.

Given a natural-language research request ("research a next-day-direction
strategy for AAPL over the last 3 years and tell me if it's worth trading"),
this asks Claude to plan and execute the work itself: which tools to call,
in what order, and how to react to each tool's result. The plan is *not*
hardcoded here -- the Orchestrator's job is to expose the tool fleet and
run the tool-calling loop; Claude decides the sequence of calls.

Usage:
    python -m quantdesk.orchestrator.orchestrator "Research a strategy for AAPL"

Requires ANTHROPIC_API_KEY to be set in the environment.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os

from anthropic import Anthropic

from quantdesk.orchestrator.mcp_client import MultiServerMCPClient
from quantdesk.utils.logging import get_logger

log = get_logger(__name__)

MODEL = os.environ.get("QUANTDESK_ORCHESTRATOR_MODEL", "claude-sonnet-4-5")
MAX_TOOL_TURNS = 12

SYSTEM_PROMPT = """You are the research orchestrator for QuantDesk, a multi-agent \
trading-research system. You have tools from five specialist agents:

- data.*      fetch and cache OHLCV market data
- feature.*   build engineered features + a next-day-direction target
- model.*     train/validate models and register the best one
- backtest.*  run a cost-aware, walk-forward, out-of-sample backtest
- risk.*      check position-sizing and drawdown limits

For a research request, plan and execute the necessary steps yourself \
(you generally need to fetch data, build a model, and run a backtest, \
roughly in that order -- but decide based on what each tool actually \
returns, not a fixed script). Be skeptical of your own results: if a \
Sharpe ratio looks implausibly high, say so rather than presenting it as \
a clear win. When you have a final answer, summarize the walk-forward \
performance, note whether risk checks passed, and give an honest, \
caveated verdict on whether the strategy looks worth trading -- most \
single-ticker daily-direction strategies on public data will NOT show a \
robust, high-confidence edge, and it is more useful to say that plainly \
than to oversell a marginal backtest."""


async def run_research_session(user_request: str) -> str:
    client = Anthropic()

    async with MultiServerMCPClient() as mcp_client:
        tools = mcp_client.anthropic_tool_defs()
        messages: list[dict] = [{"role": "user", "content": user_request}]

        for turn in range(MAX_TOOL_TURNS):
            response = client.messages.create(
                model=MODEL,
                max_tokens=2000,
                system=SYSTEM_PROMPT,
                tools=tools,
                messages=messages,
            )
            messages.append({"role": "assistant", "content": response.content})

            tool_calls = [block for block in response.content if block.type == "tool_use"]
            if not tool_calls:
                return "".join(
                    block.text for block in response.content if block.type == "text"
                )

            tool_results = []
            for call in tool_calls:
                log.info("[turn %d] calling %s(%s)", turn, call.name, call.input)
                result_text = await mcp_client.call(call.name, call.input)
                tool_results.append(
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "content": result_text,
                    }
                )
            messages.append({"role": "user", "content": tool_results})

        return (
            "Reached the maximum number of tool-calling turns without a final "
            "answer -- inspect the transcript above; the model may be stuck in "
            "a retry loop or the request may need to be narrowed."
        )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a QuantDesk research session")
    parser.add_argument("request", help="Natural-language research request")
    args = parser.parse_args()

    answer = asyncio.run(run_research_session(args.request))
    print("\n" + "=" * 80)
    print(answer)
    print("=" * 80)


if __name__ == "__main__":
    main()
