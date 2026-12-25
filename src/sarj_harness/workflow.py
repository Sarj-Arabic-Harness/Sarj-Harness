"""Optional per-conversation workflow support. Only caller-visible events enter this state."""
from collections import deque
from dataclasses import dataclass
from hashlib import sha256
import json

from .codec import encode
from .contracts import QUESTION_TOOL
from .errors import HarnessError
from .observations import action_names, public_protocol
from .workflow_guidance import guidance


FEATURES = frozenset({"actions", "communication", "state", "recovery", "evidence"})
_ACTIONS = {"sarj_final": "final", "sarj_ask_user": "ask_user",
            "sarj_assistant_message": "assistant_message", QUESTION_TOOL: "ask_user"}
_LOCATORS = frozenset({"source_id", "document_id", "page", "page_number", "line", "start_line",
                       "end_line", "line_start", "line_end", "passage_id", "citation", "reference",
                       "references", "citations", "guide_id", "document", "lines", "passage", "source"})
_ARTIFACT = frozenset({"artifact_id", "file_id", "filename", "path", "revision", "version",
                       "artifact", "export_id", "artifact_path", "revision_id", "sha256"})
# A pointer to the public receipt is safer than copying user-authored strings into
# system instructions. Only these fixed names and bounded numbers enter the index.
_NUMERIC = frozenset({"page", "page_number", "line", "start_line", "end_line", "line_start", "line_end",
                      "revision", "version"})


@dataclass(frozen=True)
class WorkflowOptions:
    mode: str = "baseline"
    features: frozenset[str] = frozenset()

    def __post_init__(self):
        if (self.mode not in ("baseline", "assisted") or not isinstance(self.features, frozenset)
                or not self.features <= FEATURES):
            raise HarnessError("invalid_workflow")

    @classmethod
    def resolve(cls, mode="baseline", enable=(), disable=()):
        if ((mode == "baseline" and disable) or (mode == "assisted" and enable)
                or not set(disable) <= FEATURES):
            raise HarnessError("invalid_workflow")
        return cls(mode, FEATURES.difference(disable) if mode == "assisted" else frozenset(enable))

    def metadata(self):
        return {"version": 1, "mode": self.mode, "features": sorted(self.features)}


def _fingerprint(name, args, error):
    # The transport call ID changes on every attempt. Business keys and typed
    # values are significant, even if two objects only differ by a JSON type.
    key = [name, args, error.get("code"), error.get("current_revision")]
    return sha256(json.dumps(key, sort_keys=True, ensure_ascii=False).encode("utf-8")).digest()


def _locators(value):
    """Bound traversal and copy only known field labels and numeric locations."""
    found, numbers = set(), {}
    stack = [(value, 0)]
    for _ in range(64):
        if not stack:
            break
        item, depth = stack.pop()
        if isinstance(item, dict):
            for key in (_LOCATORS | _ARTIFACT).intersection(item):
                if item[key] in (None, "", [], {}):
                    continue
                found.add(key)
                if key in _NUMERIC and type(item[key]) is int and 0 <= item[key] < 10**9:
                    numbers.setdefault(key, set()).add(item[key])
            if depth < 3:
                stack.extend((item[key], depth + 1) for key in
                             ("result", "data", "passages", "results", "artifact", "lines", "citations")
                             if key in item)
        elif isinstance(item, list) and depth < 3:
            stack.extend((entry, depth + 1) for entry in item[:8])
    # Never collapse disparate passages into a single invented range.
    return found, {key: next(iter(values)) for key, values in sorted(numbers.items()) if len(values) == 1}


class Workflow:
    def __init__(self, options, public, language):
        self.options = options
        self.features = options.features
        self.language = language
        self.final_tool = public.final_tool
        self.protocol = public_protocol(public.context)
        self.bridge = action_names(self.protocol) is not None
        self.last_user = self.proposal = self.last_observation = None
        self.last_commit = None
        self.recovery = self.last_rejection = None
        self.conflict_draft = None
        self.repeats = 0
        self.sources = deque(maxlen=4)
        self.artifact = None
        self.guide_read = False
        self.commit_verifiers = (public.commit_verification or {}) if "recovery" in self.features else {}
        self.commit_lookup = None
        self.commit_lookup_arguments = None
        self.commit_lookup_received = False

    def available(self, tools):
        allowed = action_names(self.protocol)
        if "actions" in self.features and "allowed_actions" in self.protocol and allowed is None:
            raise HarnessError("invalid_allowed_actions")
        # An update can only narrow or restore the original public declarations.
        if "actions" in self.features and allowed is not None:
            tools = [t for t in tools if ("final" if t["name"] == self.final_tool else
                                         _ACTIONS.get(t["name"], "tool_call")) in allowed]
        if self.commit_lookup is None:
            return tools
        # Once a write's effect is uncertain, the caller-approved read and the
        # eventual final answer are the only permitted actions for this task.
        names = {self.commit_lookup}
        if self.commit_lookup_received:
            names.add(self.final_tool)
        elif not any(t["name"] == self.commit_lookup for t in tools):
            raise HarnessError("tool_commit_unknown")
        return [t for t in tools if t["name"] in names]

    def permits_final(self):
        if self.commit_lookup is not None and not self.commit_lookup_received:
            return False
        allowed = action_names(self.protocol)
        return "actions" not in self.features or allowed is None or "final" in allowed

    def validate_lookup(self, decision):
        if self.commit_lookup is not None and decision.arguments != self.commit_lookup_arguments:
            raise HarnessError("invalid_tool_arguments")

    def _begin_commit_lookup(self, decision, rejected):
        rule = self.commit_verifiers.get(decision.name)
        if self.commit_lookup is not None or rejected or rule is None:
            raise HarnessError("tool_commit_unknown")
        path = rule["identifier_path"]
        identifier = decision.arguments
        for key in path:
            if not isinstance(identifier, dict) or key not in identifier:
                raise HarnessError("tool_commit_unknown")
            identifier = identifier[key]
        if not isinstance(identifier, str) or not identifier.strip():
            raise HarnessError("tool_commit_unknown")
        arguments = identifier
        for key in reversed(path):
            arguments = {key: arguments}
        self.commit_lookup = rule["read_tool"]
        self.commit_lookup_arguments = arguments
        self.last_observation = "unknown_commit"
        self.recovery = None
        self.conflict_draft = None
        self.repeats = 0

    def observe(self, decision, event, rejected, turn):
        name = decision.name
        if event.protocol is not None:
            self.protocol = {**self.protocol, **event.protocol}
        if "state" in self.features:
            if name == "sarj_ask_user" and not rejected and isinstance(decision.arguments.get("proposal"), dict):
                self.proposal = turn
            if event.user_event:
                self.last_user = turn
                if self.proposal != turn:
                    self.proposal = None
        if event.user_event:
            # A new target can require a different source. Keep the pointers but
            # never assume an earlier guide resolves the revised request.
            self.guide_read = False

        receipt = event.receipt if isinstance(event.receipt, dict) else {}
        error = receipt.get("error")
        failed = rejected or receipt.get("ok") is False or isinstance(error, dict)
        error = error if isinstance(error, dict) else receipt
        commit = error.get("commit_state", receipt.get("commit_state"))
        if commit in ("unknown", "unknown_commit", "uncertain", "indeterminate", "commit_unknown"):
            self._begin_commit_lookup(decision, rejected)
            return
        if name == self.commit_lookup:
            self.commit_lookup_received = True
        if rejected and commit not in (None, "not_committed"):
            raise HarnessError("invalid_tool_error")
        no_effect = rejected or commit == "not_committed"
        if failed:
            self.last_observation = "rejected_no_effect" if no_effect else "error"
        elif name in _ACTIONS:
            self.last_observation = "communication"
        elif commit == "committed":
            self.last_observation = "committed"
            self.last_commit = turn
        else:
            self.last_observation = "receipt"

        # The optional reviewer also uses this fact when hints are disabled.
        self._recover(name, decision.arguments, error, failed, no_effect)

        if "evidence" in self.features and not failed and name not in _ACTIONS:
            fields, positions = _locators(receipt)
            pointer = {"turn": turn, "tool": name, **positions}
            self.guide_read |= (not event.user_event and name == "read_guide" and receipt.get("ok") is True
                                and receipt.get("result") not in (None, "", [], {}))
            if fields & _LOCATORS or name in ("read_guide", "read_document"):
                self.sources.append({**pointer, "fields": sorted(fields & _LOCATORS)[:8]})
            if fields & _ARTIFACT:
                self.artifact = {**pointer, "fields": sorted(fields & _ARTIFACT)[:6]}

    def _recover(self, name, args, error, failed, no_effect):
        self.recovery = None
        self.conflict_draft = None
        if not failed or not no_effect:
            self.last_rejection = None
            self.repeats = 0
            if failed:
                self.recovery = "unresolved"
            return
        signature = _fingerprint(name, args, error)
        self.repeats = self.repeats + 1 if self.last_rejection == signature else 1
        self.last_rejection = signature
        code = str(error.get("code", "")).upper()
        if "CONFLICT" in code or "STALE" in code or "REVISION" in code:
            self.recovery = "conflict"
            self.conflict_draft = _fingerprint(name, args, {})
        elif "DENIED" in code or "PERMISSION" in code or "UNAUTHORIZED" in code:
            self.recovery = "permission"
        elif error.get("retryable") is True or code in ("TEMPORARY", "TEMPORARY_FAILURE"):
            self.recovery = "transient"
        else:
            self.recovery = "correct"

    def repeats_conflict(self, name, args):
        return self.conflict_draft is not None and self.conflict_draft == _fingerprint(name, args, {})

    def advice(self, tools, model_left, external_left, review=None):
        cues, index = [], {}
        names = {t["name"] for t in tools}
        if "state" in self.features:
            cues.append("plan")
            index.update(model_calls_left=model_left, external_calls_left=external_left)
            if self.last_observation:
                index["last_event"] = self.last_observation
            if self.last_commit:
                index["last_commit_turn"] = self.last_commit
                cues.append("committed")
            if self.last_user:
                index["last_user_turn"] = self.last_user
                cues.append("correction")
            if self.proposal:
                index["proposal_turn"] = self.proposal
                cues.append("proposal")
            if names.intersection({"sarj_ask_user", QUESTION_TOOL}):
                cues.append("clarify")
            if model_left <= 1 or external_left < 1:
                cues.append("budget")
        if self.recovery and "recovery" in self.features:
            cues.append(self.recovery)
            if self.repeats >= 2:
                index["consecutive_rejections"] = self.repeats
                if self.recovery != "transient":
                    cues.append("repeat")
        if self.commit_lookup is not None:
            cues.append("commit_lookup_done" if self.commit_lookup_received else "commit_lookup")
            index["commit_lookup_tool"] = self.commit_lookup
        if "evidence" in self.features:
            if "read_guide" in names and not self.guide_read:
                cues.append("guide")
            if self.sources:
                index["source_receipts"] = list(self.sources)
            if self.artifact:
                index["latest_artifact_fields"] = self.artifact
                cues.append("artifact")
            if self.sources or names.intersection({"read_guide", "read_document"}):
                cues.append("cite")
        if "communication" in self.features:
            if "sarj_ask_user" in names:
                cues.append("question")
            if "sarj_final" in names:
                cues.append("final_tool")
            schema = self.protocol.get("response_schema")
            if isinstance(schema, dict) and schema.get("type") in ("object", "array", "number", "integer", "boolean"):
                cues.append("structured")
            cues.append("verify")
        if review:
            cues.append(review)
        prompt = guidance(self.language, cues)
        if index:
            prompt += "\n" + encode(index)
        return prompt, cues, index
