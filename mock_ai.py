"""AI 응답 모듈 (가짜 AI, 외부 API 없음).

화면(app.py)은 backend.py를 거쳐 ask() 하나만 호출한다.
ask() 안에서 4단계 파이프라인이 돈다:
    preprocess(전처리) → classify(의도 분류) → generate(응답 생성) → postprocess(후처리)

입력은 개인정보가 마스킹된 문장이어야 한다 (backend.py에서 처리).
반환값: {"intent": 분류 또는 None, "answer": 답변, "source": 근거 규정, "escalate": 상담원 이관 여부}
"""

import re
import time

# ── ① 의도 사전 (위에 있는 분류가 먼저 검사됨: 민감한 환불을 우선)
INTENTS = {
    "환불": ["환불", "반품", "돈 돌려"],
    "교환": ["교환", "사이즈", "바꿔", "바꾸", "불량", "파손", "깨져", "고장", "찢어", "하자", "오배송", "잘못 왔", "다른 상품"],
    "배송": ["배송", "택배", "도착", "언제 와", "안 왔", "송장", "출고"],
}

# ── ② 응답 템플릿: (답변, 근거 규정)
TEMPLATES = {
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

# 근거 규정이 없을 때의 기본 응답 (임의로 답을 만들지 않는다)
UNKNOWN_ANSWER = "담당자 확인 필요: 배송·환불·교환 중 해당하는 내용을 찾지 못했습니다. 상담원이 직접 확인해 주세요."
EMPTY_INPUT_ANSWER = "입력해 주세요"

# ── ③ 예외 상황 키워드
# 자동으로 결정하지 않고 담당자에게 바로 넘기는 문의 (기획안: 법률·분쟁, 개인정보 변경, 결제 취소)
LEGAL_WORDS = ["소비자원", "소비자보호", "신고", "고소", "소송", "법적", "법원", "변호사", "공정위", "사기"]
PRIVACY_WORDS = ["개인정보 삭제", "개인정보 변경", "개인정보 수정", "정보 삭제", "주소 변경", "번호 변경", "탈퇴", "계정 삭제"]
PAYMENT_WORDS = ["결제 취소", "결제취소", "카드 취소", "카드취소", "승인 취소", "중복 결제", "이중 결제"]
# 강한 불만 표현: 사과를 먼저 하고 상담원이 확인한다
ANGRY_WORDS = ["화가", "화나", "짜증", "최악", "어이없", "황당", "열받", "불친절", "답답"]
# 상품 불량·파손: 사진 확인이 필요하다
DEFECT_WORDS = ["불량", "파손", "깨져", "고장", "찢어", "하자", "오배송", "잘못 왔", "다른 상품"]

ESCALATIONS = [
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


def preprocess(text: str) -> str:
    """전처리: 앞뒤 공백을 제거한다."""
    return text.strip()


def classify(text: str) -> str:
    """의도 분류: 배송·환불·교환·기타 중 하나를 돌려준다."""
    # "배송지를 바꾸고 싶어요"의 '바꾸'가 교환으로 오분류되지 않게 한다 (환불 키워드가 있으면 환불 우선)
    if "배송지" in text and not any(word in text for word in INTENTS["환불"]):
        return "배송"
    for intent, words in INTENTS.items():
        if any(word in text for word in words):
            return intent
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


def generate(intent: str, text: str) -> dict:
    """응답 생성: 의도와 문의 내용에 맞는 답변·근거·이관 여부를 만든다."""
    # 1) 자동 결정 금지 문의: 정책 답변을 만들지 않고 바로 이관
    for words, answer, source in ESCALATIONS:
        if _has(text, words):
            return {"answer": answer, "source": source, "escalate": True}

    # 1-2) 배송지 변경: 이미 출고됐을 수 있어 출고 여부 확인이 필요하다
    if "배송지" in text and _has(text, ["변경", "바꾸", "바꿔", "수정"]):
        return {
            "answer": "배송지 변경은 출고 여부 확인이 필요해 자동으로 처리하지 않습니다. 담당자가 확인 후 안내드리겠습니다.",
            "source": "이관 기준: 배송지 변경",
            "escalate": True,
        }

    # 2) 근거 규정이 없는 문의
    if intent not in TEMPLATES:
        return {"answer": UNKNOWN_ANSWER, "source": "", "escalate": True}

    # 3) 분류별 답변 + 예외 상황
    answer, source = TEMPLATES[intent]
    escalate = False
    days = elapsed_days(text)

    if intent in ("교환", "환불") and _has(text, DEFECT_WORDS):
        answer, source, escalate = DEFECT_ANSWER, "교환 정책 3조", True
    elif intent == "배송" and days is not None and days > DELIVERY_LIMIT_DAYS:
        answer, escalate = DELAY_ANSWER.format(limit=DELIVERY_LIMIT_DAYS), True
    elif intent in ("환불", "교환") and days is not None and days > RETURN_LIMIT_DAYS:
        answer, escalate = OVERDUE_ANSWER.format(limit=RETURN_LIMIT_DAYS), True

    # 4) 강한 불만: 사과를 앞에 붙이고 상담원이 확인
    if _has(text, ANGRY_WORDS):
        escalate = True
        if not answer.startswith(APOLOGY):
            answer = APOLOGY + answer

    return {"answer": answer, "source": source, "escalate": escalate}


def postprocess(answer: str, delay: float) -> str:
    """후처리: 지연 후 반환한다 (실제 AI 같은 느낌)."""
    time.sleep(delay)
    return answer


def ask(text: str, delay: float = 0.5) -> dict:
    """화면(backend)이 부르는 함수. 질문 하나를 받아 응답 딕셔너리를 돌려준다."""
    text = preprocess(text)
    if not text:
        return {"intent": None, "answer": EMPTY_INPUT_ANSWER, "source": "", "escalate": False}
    intent = classify(text)
    result = generate(intent, text)
    result["answer"] = postprocess(result["answer"], delay)
    return {"intent": intent, **result}
