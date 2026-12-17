"""데이터 처리 모듈.

입력 검사, 개인정보 마스킹, mock_ai 호출(오류·지연·빈 응답 방어), 통계·CSV 변환을 맡는다.
화면(Streamlit) 코드는 넣지 않는다.
"""

import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor

import mock_ai

CATEGORIES = ["배송", "환불", "교환", "기타"]
MASK = "***"
MAX_LENGTH = 500            # 문의 길이 제한 (AI 비용·오입력 방지)
AI_TIMEOUT_SECONDS = 5      # 이 시간 안에 답이 안 오면 오류 안내를 보여 준다
DEFAULT_DELAY = 0.5         # mock AI 응답 지연 (실제 AI 같은 느낌)

ERROR_ANSWER = "일시적인 오류로 답변을 만들지 못했습니다. 잠시 후 다시 시도해 주세요."
EMPTY_ANSWER = "답변을 만들지 못했습니다. 다시 시도해 주세요."

# 개인정보 패턴 (이메일 → 카드번호 → 전화번호 → 주문번호 순서로 가린다)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
CARD_RE = re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)")
PHONE_RE = re.compile(r"(?<!\d)01[016789][-\s]?\d{3,4}[-\s]?\d{4}(?!\d)")
ORDER_RE = re.compile(r"(?<!\d)\d{8,}(?!\d)")  # 8자리 이상 숫자는 주문번호로 본다


def validate_inquiry(text: str) -> str:
    """입력이 처리할 수 있는지 검사한다. 문제가 있으면 안내 문구, 없으면 빈 문자열."""
    if not text or not text.strip():
        return "질문을 입력해 주세요."
    if len(text) > MAX_LENGTH:
        return f"문의는 {MAX_LENGTH}자 이하로 입력해 주세요. (현재 {len(text)}자)"
    return ""


def mask_pii(text: str) -> str:
    """이메일·카드번호·전화번호·주문번호를 *** 로 바꾼다."""
    for pattern in (EMAIL_RE, CARD_RE, PHONE_RE, ORDER_RE):
        text = pattern.sub(MASK, text)
    return text


def _call_ai(masked: str, delay: float) -> dict:
    """mock_ai.ask()를 시간 제한을 두고 호출한다 (너무 오래 걸리면 TimeoutError)."""
    pool = ThreadPoolExecutor(max_workers=1)
    future = pool.submit(mock_ai.ask, masked, delay)
    try:
        return future.result(timeout=AI_TIMEOUT_SECONDS)
    finally:
        pool.shutdown(wait=False)  # 늦게 끝나는 작업을 기다리지 않는다


def handle_inquiry(text: str, delay: float = DEFAULT_DELAY) -> dict:
    """문의 1건 처리: 마스킹 → AI 호출 → 응답 정리.

    AI가 예외를 내거나, 너무 오래 걸리거나, 빈 응답을 줘도 앱이 멈추지 않고
    안내 문구와 함께 상담원 이관으로 처리한다. 원문은 돌려주지 않는다.
    """
    original = text.strip()
    masked = mask_pii(original)
    result = {
        "category": "기타",
        "answer": ERROR_ANSWER,
        "source": "",
        "escalate": True,
        "masked": masked,
        "was_masked": masked != original,
    }
    try:
        ai = _call_ai(masked, delay)
        answer = (ai.get("answer") or "").strip()
        intent = ai.get("intent")
        if not answer:
            result["answer"] = EMPTY_ANSWER
            return result
        result.update(
            category=intent if intent in CATEGORIES else "기타",
            answer=answer,
            source=ai.get("source") or "",
            escalate=bool(ai.get("escalate")) or intent not in CATEGORIES or intent == "기타",
        )
    except Exception:  # TimeoutError, 예외, 형식 오류 모두 안내 문구로 처리
        pass
    return result


def count_by_category(messages: list) -> dict:
    """대화 기록에서 분류별 문의 건수를 센다 (0건인 분류도 포함)."""
    counts = {category: 0 for category in CATEGORIES}
    for message in messages:
        if message.get("role") == "assistant":
            counts[message["category"]] += 1
    return counts


def count_escalated(messages: list) -> int:
    """상담원 이관이 필요한 문의 건수."""
    return sum(1 for m in messages if m.get("role") == "assistant" and m.get("escalate"))


def to_csv(messages: list) -> bytes:
    """대화 기록을 CSV로 만든다 (엑셀 한글 깨짐 방지를 위해 utf-8-sig)."""
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["역할", "분류", "내용", "근거", "상담원 이관"])
    for message in messages:
        writer.writerow([
            "고객" if message["role"] == "user" else "AI",
            message.get("category", ""),
            message["content"],
            message.get("source", ""),
            "필요" if message.get("escalate") else "",
        ])
    return buffer.getvalue().encode("utf-8-sig")
