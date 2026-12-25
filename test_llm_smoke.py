import asyncio
import json
import os
import socket
import subprocess
import sys
import time
import traceback

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

import agent


def available_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def run_smoke(base_url):
    with httpx.Client(timeout=5) as client:
        for _ in range(50):
            try:
                response = client.get(base_url + "/openapi.json")
                response.raise_for_status()
                break
            except httpx.HTTPError:
                await asyncio.sleep(0.2)
        else:
            raise RuntimeError("The temporary FastAPI server did not start.")

        response = client.post(
            base_url + "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
        )
        response.raise_for_status()
        token = response.json()["token"]

    async with streamablehttp_client(
        base_url + "/mcp",
        headers={"Authorization": "Bearer " + token},
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools
            search_tool = next(t for t in tools if t.name == "search_restaurants")
            model_tool = {
                "type": "function",
                "function": {
                    "name": search_tool.name,
                    "description": search_tool.description,
                    "parameters": search_tool.inputSchema,
                },
            }

    response, _ = await agent.llm(
        [
            {"role": "system", "content": "Reply with the exact words: Genie LLM response verified."},
            {"role": "user", "content": "Run the response smoke test."},
        ],
        [],
    )
    if not (response.get("content") or "").strip():
        raise AssertionError("The model returned no text response.")

    response, _ = await agent.llm(
        [
            {
                "role": "system",
                "content": "Always call search_restaurants with veg_only=true. Do not answer in text.",
            },
            {
                "role": "user",
                "content": "Search vegetarian restaurants in my city.",
            },
        ],
        [model_tool],
        tool_choice="required",
    )
    calls = response.get("tool_calls") or []
    if not calls or calls[0]["function"]["name"] != "search_restaurants":
        raise AssertionError("The model did not return a search_restaurants tool call.")

    args = json.loads(calls[0]["function"]["arguments"] or "{}")
    if not isinstance(args, dict):
        raise AssertionError("The model returned invalid tool arguments.")
    async with streamablehttp_client(
        base_url + "/mcp",
        headers={"Authorization": "Bearer " + token},
    ) as (read_stream, write_stream, _):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            result = await session.call_tool("search_restaurants", args)
            if result.isError:
                raise AssertionError("The MCP server rejected the model-generated tool call.")

    print("LLM text response: PASS")
    print("LLM tool-call response: PASS (search_restaurants)")
    print("MCP execution of model-generated call: PASS")


def main():
    try:
        agent.validate_llm_config()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        return 2

    port = available_port()
    base_url = "http://127.0.0.1:" + str(port)
    child_env = {
        **os.environ,
        "DB": ":memory:",
        "IGNORE_HOURS": "1",
        "EVAL_TOKEN_ENABLED": "true",
        "MCP_URL": base_url + "/mcp",
    }
    server = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "server:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        env=child_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        asyncio.run(run_smoke(base_url))
    except Exception as error:
        message = "".join(
            traceback.format_exception(type(error), error, error.__traceback__)
        )
        api_key = os.getenv("LLM_API_KEY", "")
        if api_key:
            message = message.replace(api_key, "[REDACTED]")
        print("LLM smoke test failed; nested exception details follow:", file=sys.stderr)
        print(message, file=sys.stderr, end="")
        return 1
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
