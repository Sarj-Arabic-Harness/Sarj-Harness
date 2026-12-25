"""The independent agent loop. External systems alone execute offered tools."""
from dataclasses import asdict, dataclass
from hashlib import sha256
import time

from . import __version__
from .catalogs import prepare_request
from .codec import decode, detached, encode
from .contracts import Limits, PublicRequest, QUESTION_TOOL, RejectedToolCall
from .errors import HarnessError
from .profiles import Profile
from .model_api import TurnRequest
from .observations import history_items, observe
from .provider import wire_for
from .review import communication_mismatch
from .tool_guidance import VERSION as TOOL_GUIDANCE_VERSION, tool_guidance
from .workflow import Workflow, WorkflowOptions


@dataclass(frozen=True)
class Action:
    call_id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class FinalReply:
    termination: str
    answer: object


def _review(decision, workflow, tools, invalid_terminal):
    if isinstance(decision, Action):
        if workflow.repeats_conflict(decision.name, decision.arguments):
            return "review_conflict"
        name, draft = decision.name, decision.arguments
    elif decision.termination == "finished":
        name, draft = None, decision.answer
    else:
        return None
    if invalid_terminal or communication_mismatch(name, draft, tools, workflow.protocol, workflow.final_tool):
        return "review_format"
    return None


def decide_turn(items, allowed, seen):
    """Interpret public native events identically on every API family."""
    calls = [item for item in items if item["kind"] == "call"]
    refusals = [item["text"] for item in items if item["kind"] == "refusal"]
    if not calls:
        answer = "\n".join(refusals or [item["text"] for item in items if item["kind"] == "text"])
        if not answer.strip():
            raise HarnessError("empty_model_answer")
        return FinalReply("refused" if refusals else "finished", answer)
    if len(calls) != 1 or refusals:
        raise HarnessError("unsupported_parallel_or_refused_call")
    call = calls[0]
    call_id, name = call.get("call_id"), call.get("name")
    if not isinstance(call_id, str) or not call_id or call_id in seen:
        raise HarnessError("invalid_or_reused_call_id")
    if not isinstance(name, str) or name not in allowed:
        raise HarnessError("unoffered_tool")
    if not isinstance(call.get("arguments"), str):
        raise HarnessError("invalid_tool_arguments")
    arguments = decode(call["arguments"])
    if not isinstance(arguments, dict):
        raise HarnessError("invalid_tool_arguments")
    if name == QUESTION_TOOL and (set(arguments) != {"question"}
            or not isinstance(arguments["question"], str) or not arguments["question"].strip()):
        raise HarnessError("invalid_user_question")
    return Action(call_id, name, arguments)


class Agent:
    def __init__(self, provider, *, profile=None, limits=None, catalog_language=None, temperature=None,
                 reasoning_effort=None, record=None, clock=time.monotonic, provider_name=None,
                 user_reply_mode=None, deployment=None, workflow="baseline", review_once=False, compact_guide=False):
        if temperature is not None and (type(temperature) not in {int, float} or not 0 <= temperature <= 2):
            raise HarnessError("invalid_temperature")
        self.temperature = temperature
        if reasoning_effort not in (None, "low", "medium", "high"):
            raise HarnessError("invalid_reasoning_effort")
        self.reasoning_effort = reasoning_effort
        self.provider = provider
        self.wire = wire_for(provider, deployment)
        self.provider_name = provider_name or self.wire.name
        self.workflow = workflow if isinstance(workflow, WorkflowOptions) else WorkflowOptions.resolve(workflow)
        if type(review_once) is not bool or type(compact_guide) is not bool:
            raise HarnessError("invalid_workflow")
        self.review_once = review_once
        self.compact_guide = compact_guide
        if user_reply_mode is None:
            user_reply_mode = "user-message" if self.workflow.mode == "assisted" else "tool-result"
        if user_reply_mode not in ("tool-result", "user-message"):
            raise HarnessError("invalid_user_reply_mode")
        self.user_reply_mode = user_reply_mode
        self.deployment = deployment
        self.profile = profile or Profile()
        self.limits = limits or Limits()
        self.catalog_language = catalog_language
        self.record = record or (lambda event: None)
        self.clock = clock
        self._used = False

    def run(self, public: PublicRequest | dict, gateway):
        if self._used:
            raise HarnessError("agent_instance_already_used")
        self._used = True
        public, catalog = prepare_request(public, self.catalog_language)
        deadline = self.clock() + self.limits.max_wall_seconds
        calls = external = 0
        seen = set()
        measured_usage = []
        tools = detached(public.tools)
        if public.interactive:
            tools.append({"name": QUESTION_TOOL,
                          "description": "Ask the user for missing information. This does not grant domain permission.",
                          "parameters": {"type": "object", "properties": {"question": {"type": "string", "minLength": 1}},
                                         "required": ["question"], "additionalProperties": False}, "strict": True})
        workflow = Workflow(self.workflow, public, self.profile.controller_language)
        required = set()
        if tools:
            required.add("tools")
        if any(tool["strict"] for tool in tools):
            required.add("strict_tools")
        if self.temperature is not None:
            required.add("temperature")
        if self.reasoning_effort is not None:
            required.add("reasoning_effort")
        capabilities = getattr(self.provider, "capabilities", self.wire.capabilities)
        if self.deployment:
            self.deployment.check_tools(tools)
            if self.deployment.capabilities is not None:
                capabilities = self.deployment.capabilities.intersection(capabilities)
        if not required.issubset(capabilities):
            raise HarnessError("unsupported_provider_capability")
        history = [self.wire.user_input(encode({"request": public.request, "context": public.context}))]
        model_api = {"adapter": self.provider_name, "format": self.wire.name, "requested_model": self.provider.model,
                     "required_capabilities": sorted(required), "user_reply_mode": self.user_reply_mode}
        if self.deployment:
            model_api["deployment"] = self.deployment.receipt()

        def controller(active):
            guide = tool_guidance(active, self.profile.controller_language, compact=self.compact_guide)
            if public.final_tool and any(t["name"] == public.final_tool for t in active):
                if self.profile.controller_language == "ar":
                    guide += f"\nلإنهاء المهمة استخدم {public.final_tool} مع الإجابة في content دون نص مصاحب."
                else:
                    guide += f"\nTo submit use {public.final_tool} with the answer in content and no accompanying prose."
            return self.profile.instructions + "\n" + guide + "\nPublic policy / السياسة المعلنة:\n" + public.policy

        instructions = controller(tools)
        profile = {**self.profile.metadata(), "tool_guidance_version": (
            "native-only-v1" if self.compact_guide else TOOL_GUIDANCE_VERSION)}
        if workflow.features or self.workflow.mode != "baseline" or self.review_once:
            profile["workflow"] = {**self.workflow.metadata(), "review_once": self.review_once}
        if workflow.commit_verifiers:
            profile["workflow"]["commit_verification"] = detached(workflow.commit_verifiers)
        if public.final_tool:
            profile["final_tool"] = public.final_tool
        sampling = {} if self.temperature is None else {"temperature": self.temperature}
        reasoning = {} if self.reasoning_effort is None else {"effort": self.reasoning_effort}

        def remaining():
            left = deadline - self.clock()
            if left <= 0:
                raise HarnessError("wall_budget_exhausted")
            return left

        revision = None
        review_available = self.review_once
        try:
            while True:
                remaining()
                if calls >= self.limits.max_model_calls:
                    raise HarnessError("model_call_budget_exhausted")
                active = workflow.available(tools)
                allowed = {tool["name"] for tool in active}
                prompt = instructions if active == tools else controller(active)
                adaptive = bool(workflow.features or revision)
                if adaptive:
                    advice, cues, index = workflow.advice(active, self.limits.max_model_calls - calls,
                                                          self.limits.max_external_calls - external, revision)
                    revision = None
                    if advice:
                        prompt += "\n" + advice
                digest = sha256(prompt.encode("utf-8")).hexdigest()
                if not calls:
                    profile["effective_instructions_sha256"] = digest
                    self.record({"event": "started", "version": __version__, "requested_model": self.provider.model,
                                 "profile": detached(profile), "catalog": detached(catalog), "limits": asdict(self.limits),
                                 "sampling": sampling.copy(), "reasoning": reasoning.copy(), "model_api": detached(model_api)})
                if adaptive:
                    self.record({"event": "workflow_turn", "call_index": calls + 1, "cues": cues,
                                 "index": detached(index), "available_tools": sorted(allowed),
                                 "instructions_sha256": digest})
                turn = TurnRequest(self.provider.model, prompt, detached(history), detached(active),
                                   self.limits.max_output_tokens, self.temperature, self.reasoning_effort)
                packet = self.wire.request(turn)
                request_bytes = len(encode(packet).encode("utf-8"))
                if request_bytes > self.limits.max_request_bytes:
                    self.record({"event": "request_size_limit", "request_bytes": request_bytes,
                                 "limit_bytes": self.limits.max_request_bytes})
                    raise HarnessError("context_byte_limit_exceeded")
                calls += 1
                self.record({"event": "model_request", "call_index": calls, "request_bytes": request_bytes,
                             "payload": self.wire.trace_request(packet)})
                started = self.clock()
                try:
                    reply = detached(self.provider.generate(packet, min(remaining(), self.limits.request_timeout)))
                finally:
                    self.record({"event": "provider_timing", "call_index": calls,
                                 "elapsed_seconds": max(0, self.clock() - started)})
                self.record({"event": "model_response", "call_index": calls, "payload": self.wire.trace_response(reply)})
                remaining()
                response = self.wire.response(reply)
                usage = self._usage(response.usage)
                measured_usage.append(usage)
                self.record({"event": "assistant_turn", "call_index": calls, "returned_model": response.model,
                             "stop_reason": response.stop_reason, "usage": usage, "items": detached(response.items)})
                check_text = getattr(self.wire, "text_dispatch_error", None)
                if active and check_text:
                    error = check_text(response.items)
                    if error:
                        raise HarnessError(error)
                decision = decide_turn(response.items, allowed, seen)
                if isinstance(decision, FinalReply) and decision.termination == "finished" and not workflow.permits_final():
                    raise HarnessError("final_not_allowed")
                terminal = isinstance(decision, Action) and decision.name == public.final_tool
                invalid_terminal = terminal and (set(decision.arguments) != {"content"} or any(
                    item["kind"] == "text" and item["text"].strip() for item in response.items))
                if review_available and calls < self.limits.max_model_calls:
                    revision = _review(decision, workflow, active, invalid_terminal)
                    if revision:
                        # The draft remains in assistant_turn. It never becomes a
                        # receipt, a dispatched action or free additional budget.
                        review_available = False
                        self.record({"event": "draft_withheld", "call_index": calls, "reason": revision})
                        continue
                delivery = {}
                if terminal:
                    if invalid_terminal:
                        raise HarnessError("invalid_final_tool_call")
                    delivery = {"final_delivery": "tool", "call_id": decision.call_id}
                    decision = FinalReply("finished", decision.arguments["content"])
                if isinstance(decision, FinalReply):
                    result = {"termination": decision.termination, "answer": decision.answer,
                              "model_calls": calls, "external_calls": external, "usage_by_call": measured_usage,
                              "returned_model": response.model, "profile": dict(profile), "catalog": catalog,
                              "sampling": sampling.copy(), "reasoning": reasoning.copy(), "model_api": detached(model_api),
                              **delivery}
                    self.record({"event": "finished", "result": detached(result)})
                    return result
                call_id, name, arguments = decision.call_id, decision.name, decision.arguments
                workflow.validate_lookup(decision)
                if external >= self.limits.max_external_calls:
                    raise HarnessError("external_call_budget_exhausted")
                seen.add(call_id)
                history.extend(detached(response.replay))
                remaining()
                external += 1
                self.record({"event": "external_request", "call_id": call_id, "tool": name, "arguments": detached(arguments)})
                rejected = False
                external_started = self.clock()
                if name == QUESTION_TOOL:
                    output = gateway.ask(arguments["question"], call_id, remaining())
                    if not isinstance(output, str):
                        raise HarnessError("invalid_user_reply")
                    self.record({"event": "user_reply_received", "call_id": call_id, "question": arguments["question"],
                                 "reply": output})
                else:
                    output = gateway.invoke(name, detached(arguments), call_id, remaining())
                    if isinstance(output, RejectedToolCall):
                        rejected = True
                        self.record({"event": "tool_rejected", "call_id": call_id, "error": detached(output.error)})
                        output = {"status": "rejected_no_effect", "error": output.error}
                output = detached(output)
                self.record({"event": "external_response", "call_id": call_id, "value": detached(output),
                             "elapsed_seconds": max(0, self.clock() - external_started)})
                split = self.user_reply_mode == "user-message"
                event = observe(name, output, split_user=split, rejected=rejected,
                                bridge=workflow.bridge and (split or bool(workflow.features) or self.review_once))
                if workflow.features or self.review_once:
                    workflow.observe(decision, event, rejected, calls)
                if name != QUESTION_TOOL:
                    for reply_text in event.replies:
                        self.record({"event": "user_reply_received", "call_id": call_id, "reply": reply_text})
                history.extend(history_items(self.wire, call_id, event, rejected))
                remaining()
        except HarnessError as error:
            self.record({"event": "stopped", "code": error.code, "model_calls": calls, "external_calls": external,
                         "http_status": error.http_status})
            raise
        except Exception as error:
            self.record({"event": "stopped", "code": "controller_runtime_error", "exception_type": type(error).__name__,
                         "model_calls": calls, "external_calls": external})
            raise HarnessError("controller_runtime_error") from None

    @staticmethod
    def _usage(value):
        fields = ("input_tokens", "output_tokens", "total_tokens")
        if not isinstance(value, dict):
            return None
        return {field: value[field] if type(value.get(field)) is int and value[field] >= 0 else None for field in fields}
