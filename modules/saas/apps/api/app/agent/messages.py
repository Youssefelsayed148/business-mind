"""Fixed, server-written texts the customer sees around actions (never model text)."""

from __future__ import annotations

TEXTS: dict[str, dict[str, str]] = {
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
        "en": "The store could not do this ({code}). I'm passing you to our team.",
        "ar": "لم يتمكن المتجر من تنفيذ ذلك ({code}). سأحوّلك إلى فريقنا.",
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


def text(key: str, language: str, **values: str) -> str:
    table = TEXTS[key]
    return table.get(language, table["en"]).format(**values)
