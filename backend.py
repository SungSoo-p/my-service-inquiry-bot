"""데이터 처리 모듈.

입력 검사, 개인정보 마스킹, mock_ai 호출, 응답 해석, 통계·CSV 변환을 맡는다.
화면(Streamlit) 코드는 넣지 않는다.
"""

import csv
import io
import re

import mock_ai

CATEGORIES = ["배송", "환불", "교환", "기타"]
MASK = "***"
MAX_LENGTH = 500  # 문의 길이 제한 (AI 비용·오입력 방지)

# 개인정보 패턴 (이메일 → 카드번호 → 전화번호 → 주문번호 순서로 가린다)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
CARD_RE = re.compile(r"(?<!\d)\d{4}[- ]\d{4}[- ]\d{4}[- ]\d{4}(?!\d)")
PHONE_RE = re.compile(r"(?<!\d)01[016789][-\s]?\d{3,4}[-\s]?\d{4}(?!\d)")
ORDER_RE = re.compile(r"(?<!\d)\d{8,}(?!\d)")  # 8자리 이상 숫자는 주문번호로 본다

# mock_ai 응답 형식: "[분류][이관] 답변 (근거: 규정)"  ([이관]과 근거는 없을 수 있음)
ANSWER_RE = re.compile(
    r"^\[(?P<category>[^\]]+)\](?P<flag>\[이관\])?\s*(?P<answer>.*?)(\s*\(근거:\s*(?P<source>[^)]+)\))?$"
)


def validate_inquiry(text: str) -> str:
    """입력이 처리할 수 있는지 검사한다. 문제가 있으면 안내 문구, 없으면 빈 문자열."""
    if not text or not text.strip():
        return "문의 내용을 입력해 주세요."
    if len(text) > MAX_LENGTH:
        return f"문의는 {MAX_LENGTH}자 이하로 입력해 주세요. (현재 {len(text)}자)"
    return ""


def mask_pii(text: str) -> str:
    """이메일·카드번호·전화번호·주문번호를 *** 로 바꾼다."""
    for pattern in (EMAIL_RE, CARD_RE, PHONE_RE, ORDER_RE):
        text = pattern.sub(MASK, text)
    return text


def parse_answer(raw: str) -> dict:
    """mock_ai 응답 문자열을 분류·답변·근거·이관 여부로 나눈다."""
    match = ANSWER_RE.match(raw.strip())
    if not match:
        # 형식을 알 수 없는 응답은 임의로 믿지 않고 상담원에게 넘긴다
        return {"category": "기타", "answer": raw, "source": "", "escalate": True}
    category = match.group("category")
    if category not in CATEGORIES:
        category = "기타"
    return {
        "category": category,
        "answer": match.group("answer"),
        "source": match.group("source") or "",
        "escalate": bool(match.group("flag")) or category == "기타",
    }


def handle_inquiry(text: str) -> dict:
    """문의 1건 처리: 마스킹 → AI 호출 → 응답 해석.

    원문은 돌려주지 않는다 (마스킹된 문장만 기록에 남긴다).
    """
    masked = mask_pii(text.strip())
    result = parse_answer(mock_ai.ask(masked))
    result["masked"] = masked
    result["was_masked"] = masked != text.strip()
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
