"""Standalone CLI; no benchmark runner or imported environment implementation."""
import argparse
import os
from pathlib import Path
import sys

from .agent import Agent
from .catalogs import prepare_request
from .channel import JsonlChannel
from .codec import encode
from .contracts import Limits
from .errors import HarnessError
from .profiles import Profile
from .provider import ResponsesHTTP


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent Arabic-configurable hosted agent, using public JSONL tool exchange",
                                     fromfile_prefix_chars="@")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model")
    mode.add_argument("--check-catalogs", action="store_true", help="Check a paired begin packet offline and print its fingerprints")
    parser.add_argument("--catalog-language", choices=["en", "ar"],
                        help="Select supplied text in a paired catalog (default: English reference)")
    parser.add_argument("--controller-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--response-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--temperature", type=float, help="Sampling temperature from 0 to 2; omitted uses the provider default")
    parser.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                        help="Optional reasoning effort for compatible hosted models")
    parser.add_argument("--endpoint", default="https://api.openai.com/v1/responses")
    parser.add_argument("--api-key-env", default="OPENAI_API_KEY", help="Environment variable holding the credential for this endpoint")
    parser.add_argument("--max-model-calls", type=int, help="Default: one call per external action, plus the final reply")
    parser.add_argument("--max-external-calls", type=int, default=Limits.max_external_calls)
    parser.add_argument("--max-output-tokens", type=int, default=1024)
    parser.add_argument("--max-wall-seconds", type=float, default=120)
    parser.add_argument("--request-timeout", type=float, default=30)
    parser.add_argument("--max-request-bytes", type=int, default=Limits.max_request_bytes)
    parser.add_argument("--trace", type=Path, help="New UTF-8 JSONL trace file; existing files are never overwritten")
    args = parser.parse_args(argv)
    if args.check_catalogs and (args.trace or args.catalog_language):
        parser.error("--check-catalogs checks both languages without writing a run trace")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
    channel = JsonlChannel(sys.stdin.fileno(), sys.stdout)
    trace = None
    try:
        profile = Profile(args.controller_language, args.response_language)
        limits = Limits(args.max_model_calls, args.max_external_calls, args.max_output_tokens,
                        args.max_wall_seconds, args.request_timeout, args.max_request_bytes)
        if not args.check_catalogs:
            provider = ResponsesHTTP(args.model, os.environ.get(args.api_key_env, ""), args.endpoint)
        if args.trace is not None:
            trace = args.trace.open("x", encoding="utf-8")

        def record(event):
            if trace is not None:
                trace.write(encode(event) + "\n")
                trace.flush()

        opening = channel.read(limits.max_wall_seconds)
        if not isinstance(opening, dict) or set(opening) != {"kind", "public"} or opening["kind"] != "begin":
            raise HarnessError("invalid_begin_packet")
        if args.check_catalogs:
            catalogs = [prepare_request(opening["public"], language)[1] for language in ("en", "ar")]
            channel.send({"kind": "catalog_check", "catalogs": catalogs})
            return 0
        result = Agent(provider, profile=profile, limits=limits, catalog_language=args.catalog_language,
                       temperature=args.temperature, reasoning_effort=args.reasoning_effort, record=record).run(opening["public"], channel)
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
