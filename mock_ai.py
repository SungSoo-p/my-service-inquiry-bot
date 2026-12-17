"""AI 응답 모듈 (가짜 AI).

외부 API를 호출하지 않고, 키워드 규칙으로 문의를 분류해 답변 초안을 돌려준다.
입력은 반드시 개인정보가 마스킹된 문장이어야 한다 (backend.py에서 처리).

응답 형식: "[분류] 답변 (근거: 규정)"
상담원 확인이 필요하면 분류 뒤에 [이관] 표시가 붙는다: "[분류][이관] 답변 (근거: 규정)"
"""

import re

# ── 분류 키워드 (위에 있는 분류가 먼저 검사됨: 민감한 환불을 우선)
KEYWORDS = {
    "환불": ["환불", "반품", "돈 돌려"],
    "교환": ["교환", "사이즈", "바꿔", "바꾸", "불량", "파손", "깨져", "고장", "찢어", "하자", "오배송", "잘못 왔"],
    "배송": ["배송", "택배", "도착", "언제 와", "안 왔", "송장", "출고"],
}

# ── 정상 답변 초안과 근거 규정
ANSWERS = {
    "배송": (
        "주문 후 2~3일 안에 출고되며, 마이페이지 › 주문내역에서 송장을 조회할 수 있습니다.",
        "배송 정책 2조",
    ),
    "환불": (
        "수령 후 7일 안에 마이페이지에서 신청할 수 있습니다.",
        "환불 정책 1조",
    ),
    "교환": (
        "수령 후 7일 안에 미착용 상품에 한해 교환 신청이 가능합니다.",
        "교환 정책 1조",
    ),
}

# ── 예외 상황 키워드
# 자동으로 결정하지 않고 담당자에게 바로 넘기는 문의 (기획안: 법률·분쟁, 개인정보 변경, 결제 취소)
LEGAL_WORDS = ["소비자원", "소비자보호", "신고", "고소", "소송", "법적", "법원", "변호사", "공정위", "사기"]
PRIVACY_WORDS = ["개인정보 삭제", "개인정보 변경", "개인정보 수정", "정보 삭제", "주소 변경", "번호 변경", "탈퇴", "계정 삭제"]
PAYMENT_WORDS = ["결제 취소", "결제취소", "카드 취소", "카드취소", "승인 취소", "중복 결제", "이중 결제"]
# 강한 불만 표현: 사과를 먼저 하고 상담원이 확인한다
ANGRY_WORDS = ["화가", "화나", "짜증", "최악", "어이없", "황당", "열받", "불친절", "답답"]
# 상품 불량·파손: 사진 확인이 필요하다
DEFECT_WORDS = ["불량", "파손", "깨져", "고장", "찢어", "하자", "오배송", "잘못 왔"]

ESCALATION_ANSWERS = [
    (LEGAL_WORDS, "법률·분쟁성 문의는 자동으로 답변하지 않고 담당자에게 바로 전달합니다. 접수되었으며 담당자가 확인 후 연락드리겠습니다.", "이관 기준: 법률·분쟁"),
    (PRIVACY_WORDS, "개인정보·계정 변경은 본인 확인이 필요해 자동으로 처리하지 않습니다. 담당자가 확인 후 안내드리겠습니다.", "이관 기준: 개인정보"),
    (PAYMENT_WORDS, "결제 취소는 자동으로 처리하지 않습니다. 담당자가 결제 내역을 확인한 뒤 안내드리겠습니다.", "이관 기준: 결제 취소"),
]

# ── 경과 일수 기준
DELIVERY_LIMIT_DAYS = 3   # 배송: 주문 후 출고 기한
RETURN_LIMIT_DAYS = 7     # 환불·교환: 수령 후 신청 기한

# "5일 지났", "2주째", "한 달 전" 같은 표현에서 경과 일수를 뽑는다
UNIT_DAYS = {"일": 1, "주일": 7, "주": 7, "개월": 30, "달": 30}
ELAPSED_RE = re.compile(r"(\d+)\s*(주일|일|주|개월|달)\s*(?:이\s*)?(?:지났|지나|째|넘|전)")
WORD_DAYS = {"이틀": 2, "사흘": 3, "나흘": 4, "일주일": 7, "보름": 15, "한 달": 30, "한달": 30}
WORD_RE = re.compile(r"(" + "|".join(WORD_DAYS) + r")\s*(?:이\s*)?(?:지났|지나|째|넘|전)")

# ── 예외 답변
DELAY_ANSWER = (
    "불편을 드려 죄송합니다. 안내된 출고 기간({limit}일)이 지나 상담원 확인이 필요합니다. "
    "담당자가 주문 상태를 확인해 따로 연락드리겠습니다. "
    "먼저 마이페이지 › 주문내역에서 송장을 조회해 보실 수 있습니다."
)
OVERDUE_ANSWER = (
    "문의하신 시점이 신청 기한(수령 후 {limit}일)을 넘었을 수 있어 자동으로 안내하기 어렵습니다. "
    "담당자가 주문 내역을 확인한 뒤 안내드리겠습니다."
)
DEFECT_ANSWER = "상품 사진을 함께 접수해 주시면 교환 또는 환불을 도와드립니다. 상담원이 사진을 확인한 뒤 안내드리겠습니다."
APOLOGY = "불편을 드려 죄송합니다. "

# 근거 규정이 없을 때의 답변 (임의로 답을 만들지 않는다)
FALLBACK = "[기타][이관] 담당자 확인 필요: 관련 정책을 찾지 못했습니다. 상담원이 직접 확인해 주세요."


def classify(text: str) -> str:
    """문의를 배송·환불·교환·기타 중 하나로 분류한다."""
    for category, words in KEYWORDS.items():
        if any(word in text for word in words):
            return category
    return "기타"


def _has(text: str, words: list) -> bool:
    return any(word in text for word in words)


def elapsed_days(text: str):
    """문의에 적힌 경과 일수를 돌려준다. 없으면 None. 여러 개면 가장 큰 값."""
    days = [int(n) * UNIT_DAYS[unit] for n, unit in ELAPSED_RE.findall(text)]
    days += [WORD_DAYS[word] for word in WORD_RE.findall(text)]
    return max(days) if days else None


def is_delayed(text: str) -> bool:
    """문의에 적힌 경과 일수가 배송 출고 기한을 넘었는지 판단한다."""
    days = elapsed_days(text)
    return days is not None and days > DELIVERY_LIMIT_DAYS


def _format(category: str, escalate: bool, answer: str, source: str) -> str:
    flag = "[이관]" if escalate else ""
    return f"[{category}]{flag} {answer} (근거: {source})"


def ask(text: str) -> str:
    """마스킹된 문의를 받아 '[분류] 답변 (근거: 규정)' 형식의 문자열을 돌려준다."""
    category = classify(text)

    # 1) 자동 결정 금지 문의: 정책 답변을 만들지 않고 바로 이관
    for words, answer, source in ESCALATION_ANSWERS:
        if _has(text, words):
            return _format(category, True, answer, source)

    # 2) 근거 규정이 없는 문의
    if category not in ANSWERS:
        return FALLBACK

    # 3) 분류별 답변 + 예외 상황
    answer, source = ANSWERS[category]
    escalate = False
    days = elapsed_days(text)

    if category in ("교환", "환불") and _has(text, DEFECT_WORDS):
        answer, source, escalate = DEFECT_ANSWER, "교환 정책 3조", True
    elif category == "배송" and days is not None and days > DELIVERY_LIMIT_DAYS:
        answer, escalate = DELAY_ANSWER.format(limit=DELIVERY_LIMIT_DAYS), True
    elif category in ("환불", "교환") and days is not None and days > RETURN_LIMIT_DAYS:
        answer, escalate = OVERDUE_ANSWER.format(limit=RETURN_LIMIT_DAYS), True

    # 4) 강한 불만: 사과를 앞에 붙이고 상담원이 확인
    if _has(text, ANGRY_WORDS):
        escalate = True
        if not answer.startswith(APOLOGY):
            answer = APOLOGY + answer

    return _format(category, escalate, answer, source)
