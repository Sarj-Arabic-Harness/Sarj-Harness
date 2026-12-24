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
from .deployment import load_deployment
from .errors import HarnessError
from .profiles import Profile, WORKFLOW_GUIDANCE
from .provider import create_provider, provider_names
from .workflow import FEATURES, WorkflowOptions


def main(argv=None):
    parser = argparse.ArgumentParser(description="Independent Arabic-configurable hosted agent, using public JSONL tool exchange",
                                     fromfile_prefix_chars="@")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--model")
    mode.add_argument("--deployment", help="Use fanar, qwen, jais, k2, or a deployment TOML file")
    mode.add_argument("--list-providers", action="store_true", help="List built-in and installed model providers")
    mode.add_argument("--check-catalogs", action="store_true", help="Check a paired begin packet offline and print its fingerprints")
    parser.add_argument("--catalog-language", choices=["en", "ar"],
                        help="Select supplied text in a paired catalog (default: English reference)")
    parser.add_argument("--controller-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--response-language", choices=["ar", "en"], default="ar")
    parser.add_argument("--reply-grounding", choices=["baseline", "tool-result"], default="baseline",
                        help="Select the original controller or the explicit tool-result reporting instruction")
    parser.add_argument("--workflow-guidance", choices=["baseline", *WORKFLOW_GUIDANCE], default="baseline",
                        help="Test one optional public-source or write-conflict instruction")
    parser.add_argument("--temperature", type=float, help="Sampling temperature from 0 to 2; omitted uses the provider default")
    parser.add_argument("--reasoning-effort", choices=["low", "medium", "high"],
                        help="Optional reasoning effort for compatible hosted models")
    api = parser.add_mutually_exclusive_group()
    api.add_argument("--provider", help="Model API adapter (default: responses). See --list-providers")
    api.add_argument("--provider-api", choices=["responses", "anthropic-messages"],
                     help="Legacy hosted adapter selection. Bedrock Messages requires --endpoint.")
    parser.add_argument("--workflow", choices=["baseline", "assisted"], default="baseline",
                        help="Use the original loop or all public workflow aids with user-role delivery")
    parser.add_argument("--workflow-feature", action="append", choices=sorted(FEATURES), default=[],
                        help="Enable a single aid on the baseline (repeatable)")
    parser.add_argument("--without-workflow-feature", action="append", choices=sorted(FEATURES), default=[],
                        help="Disable a single aid on the assisted profile (repeatable)")
    parser.add_argument("--user-reply-mode", choices=["tool-result", "user-message"],
                        help="Override the workflow's delivery of actual clarification replies")
    parser.add_argument("--review-once", action="store_true",
                        help="Opt in to one logged, budgeted pre-dispatch revision of a conflicting or malformed draft")
    parser.add_argument("--compact-guide", action="store_true",
                        help="Omit redundant prompt layouts and retain every native schema and history event")
    parser.add_argument("--endpoint", help="API endpoint for the selected provider")
    parser.add_argument("--api-key-env", help="Name of the credential variable for this endpoint")
    parser.add_argument("--allow-unauthenticated-loopback", action="store_true",
                        help="Permit a keyless built-in adapter only for an explicit loopback endpoint")
    parser.add_argument("--max-model-calls", type=int, help="Default: one call per external action, plus the final reply")
    parser.add_argument("--max-external-calls", type=int, default=Limits.max_external_calls)
    parser.add_argument("--max-output-tokens", type=int, default=1024)
    parser.add_argument("--max-wall-seconds", type=float, default=120)
    parser.add_argument("--request-timeout", type=float, default=30)
    parser.add_argument("--max-request-bytes", type=int, default=Limits.max_request_bytes)
    parser.add_argument("--trace", type=Path, help="New UTF-8 JSONL trace file; existing files are never overwritten")
    args = parser.parse_args(argv)
    if args.provider_api:
        if args.provider_api == "anthropic-messages" and not args.endpoint:
            parser.error("--provider-api anthropic-messages requires --endpoint")
        args.provider = args.provider_api
        args.api_key_env = args.api_key_env or "OPENAI_API_KEY"
    if args.check_catalogs and (args.trace or args.catalog_language):
        parser.error("--check-catalogs checks both languages without writing a run trace")
    sys.stdout.reconfigure(encoding="utf-8", errors="strict", newline="\n")
    if args.list_providers:
        print(encode({"kind": "providers", "providers": provider_names()}))
        return 0
    channel = JsonlChannel(sys.stdin.fileno(), sys.stdout)
    trace = None
    try:
        workflow = WorkflowOptions.resolve(args.workflow, args.workflow_feature, args.without_workflow_feature)
        profile = Profile(args.controller_language, args.response_language, args.reply_grounding, args.workflow_guidance)
        limits = Limits(args.max_model_calls, args.max_external_calls, args.max_output_tokens,
                        args.max_wall_seconds, args.request_timeout, args.max_request_bytes)
        deployment = None
        if not args.check_catalogs:
            if args.deployment:
                deployment = load_deployment(args.deployment)
                if args.provider and args.provider != deployment.provider:
                    raise HarnessError("deployment_provider_mismatch")
                args.provider, args.model = deployment.provider, deployment.model
                args.endpoint = args.endpoint or os.environ.get(deployment.endpoint_env)
                args.api_key_env = args.api_key_env or deployment.api_key_env
                if not args.endpoint:
                    raise HarnessError("missing_deployment_endpoint")
                if limits.max_output_tokens > deployment.context_tokens:
                    raise HarnessError("deployment_output_exceeds_context")
            args.provider = args.provider or "responses"
            default_keys = {"responses": "OPENAI_API_KEY", "chat-completions": "OPENAI_API_KEY",
                            "anthropic-messages": "ANTHROPIC_API_KEY"}
            key_env = args.api_key_env or default_keys.get(args.provider)
            # Explicit anonymous runs must never forward ambient cloud credentials.
            key = "" if args.allow_unauthenticated_loopback else os.environ.get(key_env or "", "")
            provider = create_provider(args.provider, args.model, args.endpoint, key,
                                       allow_unauthenticated_loopback=args.allow_unauthenticated_loopback)
        if args.trace is not None:
            trace = args.trace.open("x", encoding="utf-8")

        def record(event):
            if trace is not None:
                trace.write(encode(event) + "\n")
                trace.flush()

        channel.record = record
        opening = channel.read(limits.max_wall_seconds)
        if (not isinstance(opening, dict) or set(opening) - {"kind", "public", "protocol_version"}
                or opening.get("kind") != "begin" or "public" not in opening):
            raise HarnessError("invalid_begin_packet")
        version = opening.get("protocol_version", 1)
        if type(version) is not int or version != 1:
            raise HarnessError("unsupported_public_protocol_version")
        confirmation = {"protocol_version": version} if "protocol_version" in opening else {}
        if args.check_catalogs:
            catalogs = [prepare_request(opening["public"], language)[1] for language in ("en", "ar")]
            channel.send({"kind": "catalog_check", **confirmation, "catalogs": catalogs})
            return 0
        result = Agent(provider, profile=profile, limits=limits, catalog_language=args.catalog_language,
                       temperature=args.temperature, reasoning_effort=args.reasoning_effort, record=record,
                       provider_name=args.provider, user_reply_mode=args.user_reply_mode,
                       workflow=workflow, review_once=args.review_once, compact_guide=args.compact_guide,
                       deployment=deployment).run(opening["public"], channel)
        channel.send({"kind": "final", **confirmation, **result})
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
