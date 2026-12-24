"""Fixed, server-written texts the customer sees around actions (never model text)."""

from __future__ import annotations

TEXTS: dict[str, dict[str, str]] = {
    # One open request: a plain "yes" is enough (ledger.find_plain).
    "proposal_plain": {
        "en": "Please check: {summary}\nReply YES to confirm, or tell me what to change.",
        "ar": "يرجى المراجعة: {summary}\nأرسل «نعم» للتأكيد، أو أخبرني بما تريد تغييره.",
    },
    # Several open requests, on a channel with buttons (each button knows its request).
    "proposal_tap": {
        "en": "Please check: {summary}\nTap Yes to confirm, or reply: YES {code}",
        "ar": "يرجى المراجعة: {summary}\nاضغط «نعم» للتأكيد، أو أرسل: نعم {code}",
    },
    # Channels without buttons: a numbered list follows.
    "proposal_numbers": {
        "en": "Please check: {summary}\nReply with a number:",
        "ar": "يرجى المراجعة: {summary}\nأرسل رقم اختيارك:",
    },
    "declined": {
        "en": "No problem, I won't go ahead with it. Can I help with anything else?",
        "ar": "لا مشكلة، لن أنفذ هذا الطلب. هل أساعدك في شيء آخر؟",
    },
    "change_what": {
        "en": "Sure. What would you like to change?",
        "ar": "بالتأكيد. ما الذي تريد تغييره؟",
    },
    "confirm_closed": {
        "en": "That request is closed. Tell me if you still want it and I'll prepare it again.",
        "ar": "تم إغلاق هذا الطلب. أخبرني إذا كنت ما زلت تريده وسأجهزه مرة أخرى.",
    },
    "old_button": {
        "en": "That button is from an older message. Please use the latest one.",
        "ar": "هذا الزر من رسالة قديمة. يرجى استخدام آخر رسالة.",
    },
    "too_late_to_change": {
        "en": "This request was already confirmed. To stop or change it, ask me for our team.",
        "ar": "تم تأكيد هذا الطلب من قبل. لإيقافه أو تغييره، اطلب مني تحويلك إلى فريقنا.",
    },
    # Several open requests: the code says which one.
    "proposal": {
        "en": "Please check: {summary}\nTo confirm, reply: YES {code}\n(valid for 10 minutes)",
        "ar": "يرجى المراجعة: {summary}\nللتأكيد أرسل: نعم {code}\n(صالح لمدة 10 دقائق)",
    },
    "confirm_no_match": {
        "en": "That confirmation code doesn't match an open request. Please check the code.",
        "ar": "رمز التأكيد لا يطابق أي طلب مفتوح. يرجى التحقق من الرمز.",
    },
    "confirm_expired": {
        "en": "That request expired. Tell me if you still want it and I'll prepare it again.",
        "ar": "انتهت صلاحية هذا الطلب. أخبرني إذا كنت ما زلت تريده وسأجهزه مرة أخرى.",
    },
    "confirm_awaiting_staff": {
        "en": "Thank you, confirmed. A member of our team will complete it shortly.",
        "ar": "شكراً، تم التأكيد. سيقوم أحد أفراد فريقنا بإتمامه قريباً.",
    },
    "action_done": {
        "en": "Done: {summary}",
        "ar": "تم: {summary}",
    },
    "action_done_checkout": {
        "en": "Your order is ready. Pay securely here: {url}",
        "ar": "طلبك جاهز. ادفع بأمان من هنا: {url}",
    },
    "action_already": {
        "en": "That request was already confirmed. There is nothing more to do.",
        "ar": "تم تأكيد هذا الطلب من قبل. لا يلزم أي إجراء آخر.",
    },
    "order_limit_reached": {
        "en": "You have reached the daily order limit. I'm passing you to our team.",
        "ar": "لقد وصلت إلى الحد اليومي للطلبات. سأحوّلك إلى فريقنا.",
    },
    "action_refused": {
        "en": "{reason} Nothing was changed. I'm passing you to our team so they can help.",
        "ar": "{reason} لم يتغير أي شيء. سأحوّلك إلى فريقنا ليساعدك.",
    },
    "action_failed": {
        "en": "Something went wrong and nothing was changed. I'm passing you to our team.",
        "ar": "حدث خطأ ولم يتم تغيير أي شيء. سأحوّلك إلى فريقنا.",
    },
    "action_unknown": {
        "en": "I couldn't confirm whether this went through. Our team will check and reply.",
        "ar": "لم أتمكن من التأكد من تنفيذ الطلب. سيتحقق فريقنا ويرد عليك.",
    },
    "action_rejected": {
        "en": "Our team could not complete this request: {summary}",
        "ar": "لم يتمكن فريقنا من إتمام هذا الطلب: {summary}",
    },
}


# Why the store said no, in plain words. The raw store code is for staff only.
REFUSALS: dict[str, dict[str, str]] = {
    "OUT_OF_STOCK": {
        "en": "Sorry, one of the items is out of stock now.",
        "ar": "عذراً، أحد المنتجات لم يعد متوفراً الآن.",
    },
    "UNKNOWN_VARIANT": {
        "en": "Sorry, one of the items is no longer available.",
        "ar": "عذراً، أحد المنتجات لم يعد متاحاً.",
    },
    "NOT_CANCELLABLE": {
        "en": "Sorry, this order can no longer be cancelled.",
        "ar": "عذراً، لم يعد من الممكن إلغاء هذا الطلب.",
    },
    "ALREADY_FULFILLED": {
        "en": "Sorry, this order has already been shipped.",
        "ar": "عذراً، تم شحن هذا الطلب بالفعل.",
    },
    "NOT_FOUND": {
        "en": "Sorry, the store could not find this order.",
        "ar": "عذراً، لم يجد المتجر هذا الطلب.",
    },
}
_REFUSED = {
    "en": "Sorry, the store could not do this.",
    "ar": "عذراً، لم يتمكن المتجر من تنفيذ ذلك.",
}


def refusal(code: str | None, language: str) -> str:
    table = REFUSALS.get(code or "", _REFUSED)
    return table.get(language, table["en"])


# What the customer is asked to confirm. Values come from store data, never from the model.
SUMMARIES: dict[str, dict[str, str]] = {
    "place_order": {
        "en": "Place an order: {items}. Total {total} {currency} before delivery. "
        "You will get a secure checkout link to pay.",
        "ar": "طلب جديد: {items}. الإجمالي {total} {currency} قبل التوصيل. سيصلك رابط آمن للدفع.",
    },
    "cancel_order": {
        "en": "Cancel order #{number} ({count} items, {total} {currency}).",
        "ar": "إلغاء الطلب رقم {number} (عدد القطع: {count}، {total} {currency}).",
    },
    "change_address": {
        "en": "Change the delivery address of order #{number} to: {address}.",
        "ar": "تغيير عنوان توصيل الطلب رقم {number} إلى: {address}.",
    },
}


def summary(tool: str, language: str, **values: str) -> str:
    table = SUMMARIES[tool]
    return table.get(language, table["en"]).format(**values)


def text(key: str, language: str, **values: str) -> str:
    table = TEXTS[key]
    return table.get(language, table["en"]).format(**values)
