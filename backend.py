"""데이터 처리 모듈.

입력 검사, 개인정보 마스킹, mock_ai 호출(오류·지연·빈 응답 방어), 통계·CSV 변환을 맡는다.
화면(Streamlit) 코드는 넣지 않는다.
"""

import csv
import io
import re
import uuid
from concurrent.futures import ThreadPoolExecutor

import eval_cases
import mock_ai

CATEGORIES = ["배송", "환불", "교환", "주문취소", "상품", "결제", "계정", "기타"]
MASK = "***"
MAX_LENGTH = 500            # 문의 길이 제한 (AI 비용·오입력 방지)
AI_TIMEOUT_SECONDS = 5      # 이 시간 안에 답이 안 오면 오류 안내를 보여 준다
DEFAULT_DELAY = 0.5         # mock AI 응답 지연 (실제 AI 같은 느낌)

# 초안 처리 상태 (자동 발송은 없고, 상담원이 승인한 초안만 발송 대상이 된다)
STATUS_PENDING = "대기"
STATUS_APPROVED = "승인"
STATUS_ESCALATED = "이관"   # 이관이 필요한 초안을 담당자에게 넘기기로 확정
STATUS_HELD = "보류"
TARGET_ACCURACY = 0.85      # 기획안 베타 목표: 분류 정확도 85% 이상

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


def new_message_id() -> str:
    """대화 메시지를 구분하는 짧은 id."""
    return uuid.uuid4().hex[:8]


def apply_decision(messages: list, message_id: str, action: str, new_text: str = "") -> bool:
    """상담원의 결정을 답변 초안에 반영한다. 반영했으면 True.

    action: approve(승인, 이관 필요 건은 '이관') / edit_approve(수정 후 승인) / hold(보류) / reset(대기로 되돌림)
    """
    for message in messages:
        if message.get("role") != "assistant" or message.get("id") != message_id:
            continue
        if action == "edit_approve":
            new_text = (new_text or "").strip()
            if not new_text:
                return False  # 빈 답변은 승인할 수 없다
            if new_text != message["content"]:
                message.setdefault("original", message["content"])  # 수정 전 초안은 이력으로 남긴다
                message["content"] = new_text
                message["edited"] = True
            action = "approve"
        if action == "approve":
            message["status"] = STATUS_ESCALATED if message.get("escalate") else STATUS_APPROVED
        elif action == "hold":
            message["status"] = STATUS_HELD
        elif action == "reset":
            message["status"] = STATUS_PENDING
        else:
            return False
        return True
    return False


def count_status(messages: list) -> dict:
    """초안 처리 상태별 건수 (처리 상태가 없는 기록은 '대기'로 센다)."""
    counts = {STATUS_PENDING: 0, STATUS_APPROVED: 0, STATUS_ESCALATED: 0, STATUS_HELD: 0}
    for message in messages:
        if message.get("role") == "assistant":
            counts[message.get("status", STATUS_PENDING)] += 1
    return counts


def adoption_rate(messages: list):
    """초안 채택률: 승인·이관 처리된 초안 중 수정 없이 그대로 쓴 비율. 결정된 건이 없으면 None."""
    decided = [
        m for m in messages
        if m.get("role") == "assistant" and m.get("status") in (STATUS_APPROVED, STATUS_ESCALATED)
    ]
    if not decided:
        return None
    return sum(1 for m in decided if not m.get("edited")) / len(decided)


def evaluate_accuracy(cases=None) -> dict:
    """정답이 있는 문의 목록으로 분류·이관 판단 정확도를 측정한다.

    실제 서비스와 같은 경로(마스킹 → mock_ai.ask)로 돌리고, 지연은 0으로 한다.
    """
    cases = eval_cases.CASES if cases is None else cases
    rows = []
    for text, intent, escalate in cases:
        ai = mock_ai.ask(mask_pii(text), delay=0)
        rows.append({
            "text": text,
            "expected": intent, "predicted": ai["intent"],
            "expected_escalate": escalate, "predicted_escalate": ai["escalate"],
        })
    total = len(rows)
    intent_ok = sum(1 for r in rows if r["predicted"] == r["expected"])
    escalate_ok = sum(1 for r in rows if r["predicted_escalate"] == r["expected_escalate"])
    per_intent = {}
    for category in CATEGORIES:
        group = [r for r in rows if r["expected"] == category]
        if group:
            per_intent[category] = {
                "total": len(group),
                "correct": sum(1 for r in group if r["predicted"] == category),
            }
    return {
        "total": total,
        "intent_accuracy": intent_ok / total if total else 0.0,
        "escalate_accuracy": escalate_ok / total if total else 0.0,
        "per_intent": per_intent,
        "wrong": [
            r for r in rows
            if r["predicted"] != r["expected"] or r["predicted_escalate"] != r["expected_escalate"]
        ],
    }


def evaluate_all() -> dict:
    """기본 테스트 문의와, 사전을 만들 때 보지 않은 '새 표현' 문의를 각각 측정한다."""
    return {
        "basic": evaluate_accuracy(eval_cases.CASES),
        "hard": evaluate_accuracy(eval_cases.HARD_CASES),
    }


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
    writer.writerow(["역할", "분류", "내용", "근거", "상담원 이관", "처리 상태", "수정 여부"])
    for message in messages:
        writer.writerow([
            "고객" if message["role"] == "user" else "AI",
            message.get("category", ""),
            message["content"],
            message.get("source", ""),
            "필요" if message.get("escalate") else "",
            message.get("status", "") if message["role"] == "assistant" else "",
            "수정됨" if message.get("edited") else "",
        ])
    return buffer.getvalue().encode("utf-8-sig")
