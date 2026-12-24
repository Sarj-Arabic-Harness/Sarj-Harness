"""Describe the argument layout of the public functions in this Responses request."""
from .codec import encode


VERSION = "tool-input-guide-v1"

GUIDE = {
    "en": (
        "Make at most one function call in a response. Wait for its result before choosing the next action.\n"
        "Pass the chosen function's input object with the nesting shown below. Keep a named outer field "
        "even when it is the only field. The function-call transport supplies the function name separately.\n"
        "These are field layouts. Type names describe values. A ? after a quoted key means it is absent "
        "from that object's required list. Omit optional inputs when you lack their values. If you include "
        "an optional object, supply its required fields. Use the native parameters for exact constraints, "
        "alternatives and any part marked …."
    ),
    "ar": (
        "استدعِ دالة واحدة على الأكثر في الرد الواحد. انتظر نتيجتها قبل اختيار الخطوة التالية.\n"
        "مرّر مدخلات الدالة المختارة وفق البنية المبيّنة أدناه. احتفظ بالحقل الخارجي باسمه حتى لو كان "
        "الحقل الوحيد. يُرسَل اسم الدالة بصورة منفصلة.\n"
        "تبيّن هذه الصيغ ترتيب الحقول وتداخلها، وتدلّ أسماء الأنواع على نوع القيمة. تعني العلامة ? بعد "
        "اسم الحقل أنه غير مُدرج ضمن الحقول المطلوبة في ذلك المستوى. احذف الحقل الاختياري إذا لم تعرف "
        "قيمته. وإذا أدرجت مجموعة حقول اختيارية، فأدرج حقولها المطلوبة. ارجع إلى مخطط معاملات الدالة "
        "لمعرفة القيود الدقيقة والبدائل وتفاصيل أي جزء تشير إليه العلامة …."
    ),
}
EMPTY = {"en": "No functions are available in this session. Respond directly.",
         "ar": "لا تتوفر دوال في هذه الجلسة. أجب مباشرةً."}
SCALARS = {"string", "integer", "number", "boolean", "null"}


def _literal_list(values):
    # Long lists and structured literals remain available in the native declaration.
    if len(values) > 8 or any(isinstance(value, (dict, list)) for value in values):
        return "…"
    rendered = ", ".join(encode(value) for value in values)
    return rendered if len(rendered) <= 120 else "…"


def _type_layout(schema, depth):
    kind = schema.get("type")
    if kind == "object":
        props = schema.get("properties", {})
        required = schema.get("required", [])
        if not isinstance(props, dict) or not isinstance(required, list) or not all(isinstance(k, str) for k in required):
            return "…"
        fields = []
        for key in dict.fromkeys([*required, *props]):
            suffix = "" if key in required else "?"
            fields.append(f"{encode(key)}{suffix}: {_shape(props.get(key), depth + 1)}")
        if schema.get("additionalProperties") is not False or "patternProperties" in schema:
            fields.append("…")
        return "{" + ", ".join(fields) + "}"
    if kind == "array":
        item = _shape(schema.get("items"), depth + 1) if "prefixItems" not in schema else "…"
        return "[" + item + "]"
    if isinstance(kind, list) and kind and all(isinstance(t, str) and t in SCALARS for t in kind):
        return "|".join(kind)
    if set(schema) == {"required"} and isinstance(schema["required"], list):
        return "required(" + ", ".join(encode(k) for k in schema["required"]) + ")"
    return kind if isinstance(kind, str) and kind in SCALARS else ""


def _shape(schema, depth=0):
    if not isinstance(schema, dict) or depth >= 8 or "$ref" in schema or "$dynamicRef" in schema:
        return "…"
    if "const" in schema:
        return "const(" + _literal_list([schema["const"]]) + ")"
    if isinstance(schema.get("enum"), list):
        return "enum(" + _literal_list(schema["enum"]) + ")"
    parts = [_type_layout(schema, depth)]
    for keyword in ("anyOf", "oneOf", "allOf"):
        branches = schema.get(keyword)
        if isinstance(branches, list) and branches:
            alternatives = ", ".join(_shape(branch, depth + 1) for branch in branches)
            parts.append(f"{keyword}({alternatives})")
    if any(key in schema for key in ("if", "not", "dependentRequired", "dependentSchemas", "dependencies")):
        parts.append("…")
    return " ".join(filter(None, parts)) or "…"


def tool_guidance(tools, language, *, compact=False):
    if not tools:
        return EMPTY[language]
    if compact:
        return {
            "en": "Call at most one function, following its native schema exactly. Wait for the result before continuing.",
            "ar": "استدعِ دالة واحدة على الأكثر وفق مخططها المعروض بدقة وانتظر النتيجة قبل المتابعة.",
        }[language]
    rows = [f"{tool['name']}  {_shape(tool['parameters'])}" for tool in tools]
    return "\n".join([GUIDE[language], *rows])
