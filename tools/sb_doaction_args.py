"""Manual WebSocket trigger helper for Streamer.bot DoAction."""
import argparse
import asyncio
import json
import sys
import websockets


async def send_action(url: str, action_name: str, args: dict) -> int:
    async with websockets.connect(url) as ws:
        hello = json.loads(await ws.recv())
        print(f"connected: Streamer.bot {hello.get('info', {}).get('version', '?')}")
        payload = {
            "request": "DoAction",
            "id": "manual-drive",
            "action": {"name": action_name},
            "args": args,
        }
        await ws.send(json.dumps(payload))
        reply = json.loads(await ws.recv())
        status = reply.get("status", "unknown")
        print(f"status: {status}")
        if status != "ok":
            print(json.dumps(reply, indent=2))
            return 1
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Send a DoAction request to Streamer.bot WebSocket.")
    parser.add_argument("args_json", help="JSON object string of arguments to pass")
    parser.add_argument("action_name", nargs="?", default="TikTok Bridge", help="Streamer.bot action name")
    parser.add_argument("--url", default="ws://127.0.0.1:8080/", help="Streamer.bot WebSocket URL")
    ns = parser.parse_args()
    try:
        parsed_args = json.loads(ns.args_json)
        if not isinstance(parsed_args, dict):
            raise ValueError("args_json must be a JSON object")
    except Exception as exc:
        print(f"invalid args_json: {exc}", file=sys.stderr)
        return 2
    return asyncio.run(send_action(ns.url, ns.action_name, parsed_args))


if __name__ == "__main__":
    sys.exit(main())
