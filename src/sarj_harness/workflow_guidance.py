"""Short controller hints selected by observable events. No per-case examples or private rules."""

_HINTS = {
    "committed": (
        "A receipt reports a committed action. Do not duplicate it. Verify the requested outcome with a permitted read when required.",
        "يشير الإيصال إلى تنفيذ إجراء. لا تكرّره. تحقّق من النتيجة بقراءة مسموحة إذا لزم الأمر."),
    "review_format": (
        "Your draft was not submitted. Check required fields, types and nesting in the public communication schema. Produce a fresh answer or valid next action.",
        "لم تُرسَل المسودة. راجع الحقول المطلوبة وأنواعها وتداخلها في مخطط التواصل المعلن ثم قدّم ردًا جديدًا أو إجراءً صالحًا."),
    "review_conflict": (
        "An unchanged conflicting draft was withheld before execution. Recheck the latest permitted revision or explain why you cannot proceed.",
        "لم تُنفّذ المسودة المطابقة لمحاولة رُفضت لتعارض. تحقّق من آخر إصدار مسموح أو وضّح ما يمنع المتابعة."),
    "plan": (
        "Track the latest request. Choose one unresolved prerequisite at a time. Recheck scope, target, values and permission before a change. Turn numbers count model responses from 1.",
        "تابع أحدث طلب وعالج متطلبًا واحدًا في كل خطوة. تحقّق من النطاق والهدف والقيم والإذن قبل أي تغيير. تُرقّم ردود النموذج بدءًا من 1."),
    "clarify": (
        "Ask one specific question only if a consequential ambiguity remains after permitted lookups. Separate a quote from an order.",
        "اسأل سؤالًا محددًا فقط إذا بقي غموض مؤثر بعد الاستعلام المسموح. ميّز بين طلب السعر وطلب التنفيذ."),
    "correction": (
        "Check the latest user event for corrections, denial or withdrawal. Discard superseded values. Reconfirm a changed proposal if required.",
        "راجع آخر رسالة للمستخدم بحثًا عن تصحيح أو رفض أو تراجع. استبعد القيم القديمة واطلب تأكيد العرض المعدّل عند اللزوم."),
    "proposal": (
        "Compare the exact proposal with the reply and the executor's permission rules. The proposal itself grants nothing.",
        "طابق تفاصيل العرض مع الرد وقواعد إذن التنفيذ. تقديم العرض وحده لا يمنح إذنًا."),
    "budget": (
        "Budget is nearly exhausted. Finish accurately if permitted. Report anything still unresolved.",
        "شارفت المهلة أو الاستدعاءات على النفاد. أجب بدقة إن سُمح بذلك ووضّح ما بقي معلّقًا."),
    "conflict": (
        "The change was rejected. Inspect the current revision if permitted. Reconcile the change and follow operation-key and approval rules before resubmitting.",
        "رُفض التغيير لتعارض. تحقّق من الإصدار الحالي إن سُمح بذلك. راجع التغيير وقواعد مفتاح العملية والموافقة قبل إعادة التقديم."),
    "correct": (
        "No effect was recorded. Inspect the reported error and the public schema. Correct only supported values.",
        "لم يُنفّذ الإجراء. راجع الخطأ المُبلّغ عنه ومخطط المدخلات ولا تصحّح إلا بقيم موثوقة."),
    "repeat": (
        "The same attempt was rejected repeatedly. Seek new evidence or explain the blocker instead of repeating it unchanged.",
        "تكرر رفض المحاولة نفسها. ابحث عن معلومات جديدة أو اشرح العائق وتجنّب التكرار دون تغيير."),
    "transient": (
        "Follow only the stated transient retry conditions and operation-key rules.",
        "اتبع شروط إعادة المحاولة المؤقتة وقواعد مفتاح العملية المعلنة فقط."),
    "permission": (
        "Permission was denied. Respect the denial. Proceed only within current authorization.",
        "رُفض الإذن. احترم الرفض والتزم بالصلاحيات الحالية."),
    "unresolved": (
        "The effect is unresolved. Do not repeat a possibly committed action or claim success.",
        "أثر العملية غير محسوم. لا تكرّر عملية ربما نُفّذت ولا تدّعِ نجاحها."),
    "commit_lookup": (
        "The last write may have committed. Use the specified read-only lookup with the matching identifier from that write. Do not repeat the write.",
        "ربما نُفّذت عملية الكتابة الأخيرة. استخدم أداة الاستعلام المحددة بالمعرّف المطابق من تلك العملية. لا تكرر الكتابة."),
    "commit_lookup_done": (
        "Use the lookup result to report only what it verifies. If it did not establish the write outcome, say it remains uncertain. Do not repeat the write.",
        "اذكر فقط ما تؤكده نتيجة الاستعلام. إذا لم تثبت نتيجة الكتابة، فوضّح أنها لا تزال غير مؤكدة. لا تكرر الكتابة."),
    "guide": (
        "If policy requires a guide, open the relevant guide before acting. A search hit alone is insufficient.",
        "إذا اشترطت السياسة الرجوع إلى دليل فافتح الدليل المعني قبل التنفيذ. نتيجة البحث وحدها لا تكفي."),
    "cite": (
        "Check each citation against an actually observed passage supporting the claim. Copy exact source and page or line references from the original receipt.",
        "طابق كل استشهاد مع مقطع اطّلعت عليه ويدعم الادعاء. انقل معرّف المصدر وأرقام الصفحات أو الأسطر بدقة من النتيجة الأصلية."),
    "artifact": (
        "Match the requested file and revision against the actual save or export receipt. A draft alone cannot confirm publication.",
        "طابق الملف والإصدار المطلوبين مع إيصال الحفظ أو التصدير الفعلي. المسودة وحدها لا تثبت النشر."),
    "question": (
        "For sarj_ask_user use its exact schema, including all required nested proposal fields.",
        "التزم بمخطط sarj_ask_user بما فيه حقول العرض المتداخلة المطلوبة."),
    "final_tool": (
        "For sarj_final supply the actual answer in content with its declared type.",
        "عند استخدام sarj_final ضع الإجابة الفعلية في content وفق النوع المحدّد."),
    "structured": (
        "A structured answer is required. Match the public response schema exactly without a Markdown fence or surrounding text.",
        "المطلوب إجابة مهيكلة. التزم بمخطط الرد المعلن بدقة دون سياج تنسيق أو نص محيط."),
    "verify": (
        "Before finishing, check every requested part, evidence, corrections, permission and confirmed results. Preserve exact IDs, units and dates. State any limits clearly.",
        "قبل الإنهاء راجع كل جزء مطلوب والأدلة والتصحيحات والإذن والنتائج المؤكدة. حافظ على المعرّفات والوحدات والتواريخ واذكر أي قيود بوضوح."),
}


def guidance(language, cues):
    return "\n".join(_HINTS[cue][language == "ar"] for cue in cues)
