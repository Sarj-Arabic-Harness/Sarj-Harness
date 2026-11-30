"""Standalone CLI; no benchmark runner or imported environment implementation."""
import argparse
import os
from pathlib import Path
import sys

from .agent import Agent
from .channel import JsonlChannel
from .codec import encode
from .contracts import Limits, PublicRequest
from .errors import HarnessError
from .profiles import Profile
from .provider import ResponsesHTTP


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent Arabic-configurable hosted agent, using public JSONL tool exchange")
    parser.add_argument("--model", required=True)
    parser.add_argument("--controller-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--response-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--endpoint", default="https://api.openai.com/v1/responses")
    parser.add_argument("--max-model-calls", type=int, default=8)
    parser.add_argument("--max-external-calls", type=int, default=8)
    parser.add_argument("--max-output-tokens", type=int, default=1024)
    parser.add_argument("--max-wall-seconds", type=float, default=120)
    parser.add_argument("--request-timeout", type=float, default=30)
    parser.add_argument("--trace", type=Path, help="New UTF-8 JSONL trace file; existing files are never overwritten")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
    channel = JsonlChannel(sys.stdin.fileno(), sys.stdout)
    trace = None
    try:
        profile = Profile(args.controller_language, args.response_language)
        limits = Limits(args.max_model_calls, args.max_external_calls, args.max_output_tokens,
                        args.max_wall_seconds, args.request_timeout)
        provider = ResponsesHTTP(args.model, os.environ.get("OPENAI_API_KEY", ""), args.endpoint)
        if args.trace is not None:
            trace = args.trace.open("x", encoding="utf-8")

        def record(event):
            if trace is not None:
                trace.write(encode(event) + "\n")
                trace.flush()

        opening = channel.read(limits.max_wall_seconds)
        if not isinstance(opening, dict) or set(opening) != {"kind", "public"} or opening["kind"] != "begin":
            raise HarnessError("invalid_begin_packet")
        public = PublicRequest.parse(opening["public"])
        result = Agent(provider, profile=profile, limits=limits, record=record).run(public, channel)
        channel.send({"kind": "final", **result})
        return 0
    except HarnessError as error:
        channel.send({"kind": "error", "code": error.code, "http_status": error.http_status})
        return 2
    except (OSError, ValueError):
        channel.send({"kind": "error", "code": "host_io_error", "http_status": None})
        return 2
    finally:
        if trace is not None:
            trace.close()


if __name__ == "__main__":
    raise SystemExit(main())
