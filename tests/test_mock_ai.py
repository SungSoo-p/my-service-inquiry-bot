"""mock_ai 와 backend 테스트. 실행: python -m pytest"""

import pytest

import backend
import mock_ai


def handle(text):
    return backend.handle_inquiry(text)


# ── REQUIREMENTS.md 의 AI 입력 → 출력 예시 3쌍
def test_example_1_delivery_delayed():
    # 5일 경과 → 규정을 그대로 읽지 않고 사과 + 상담원 확인으로 안내
    answer = mock_ai.ask("주문한 지 5일 지났는데 배송이 안 왔어요")
    assert answer.startswith("[배송][이관] 불편을 드려 죄송합니다.")
    assert "상담원 확인이 필요" in answer
    assert "(근거: 배송 정책 2조)" in answer


def test_example_2_refund_with_masking():
    result = handle("환불하고 싶어요. 010-1234-5678로 연락 주세요")
    assert result["masked"] == "환불하고 싶어요. ***로 연락 주세요"
    assert result["category"] == "환불"
    assert result["answer"] == "수령 후 7일 안에 마이페이지에서 신청할 수 있습니다."
    assert result["source"] == "환불 정책 1조"
    assert result["escalate"] is False


def test_example_3_exchange():
    assert mock_ai.ask("사이즈가 안 맞아서 교환할게요") == (
        "[교환] 수령 후 7일 안에 미착용 상품에 한해 교환 신청이 가능합니다. (근거: 교환 정책 1조)"
    )


# ── 정상 흐름은 이관하지 않는다
def test_delivery_within_limit_gets_policy_answer():
    result = handle("배송 언제 와요? 주문한 지 2일 지났어요")
    assert result["escalate"] is False
    assert result["answer"].startswith("주문 후 2~3일 안에 출고")


# ── 분류 규칙
def test_refund_has_priority_over_delivery():
    # PDF 시나리오: 배송 지연 + 환불 요청 → 민감한 환불로 분류
    assert mock_ai.classify("배송이 안 왔어요. 환불해 주세요") == "환불"


def test_unknown_inquiry_goes_to_etc_and_escalates():
    result = handle("영업시간이 어떻게 되나요?")
    assert result["category"] == "기타"
    assert result["escalate"] is True
    assert "담당자 확인 필요" in result["answer"]


# ── 예외 상황: 경과 일수 해석
@pytest.mark.parametrize("text, days", [
    ("5일 지났어요", 5),
    ("2주째 안 와요", 14),
    ("한 달 전에 주문했어요", 30),
    ("일주일째예요", 7),
    ("이틀 지났는데요", 2),
    ("배송 언제 와요?", None),
])
def test_elapsed_days(text, days):
    assert mock_ai.elapsed_days(text) == days


def test_delay_with_weeks_is_escalated():
    result = handle("주문하고 2주째 배송이 안 와요")
    assert result["category"] == "배송"
    assert result["escalate"] is True


# ── 예외 상황: 환불·교환 기한 초과
def test_refund_past_deadline_is_escalated():
    result = handle("받은 지 10일 지났는데 환불 되나요?")
    assert result["category"] == "환불"
    assert result["escalate"] is True
    assert "신청 기한" in result["answer"]


# ── 예외 상황: 불량·파손
def test_defect_asks_for_photo_and_escalates():
    result = handle("받았는데 상품이 파손되어 있어요")
    assert result["category"] == "교환"
    assert result["escalate"] is True
    assert "사진" in result["answer"]
    assert result["source"] == "교환 정책 3조"


# ── 예외 상황: 자동 결정 금지 (법률·개인정보·결제 취소)
@pytest.mark.parametrize("text, source", [
    ("답변 안 주면 소비자원에 신고할 거예요", "이관 기준: 법률·분쟁"),
    ("회원 탈퇴하고 개인정보 삭제해 주세요", "이관 기준: 개인정보"),
    ("카드 결제 취소해 주세요", "이관 기준: 결제 취소"),
])
def test_no_auto_decision_cases_are_escalated(text, source):
    result = handle(text)
    assert result["escalate"] is True
    assert result["source"] == source


def test_legal_overrides_refund_policy_answer():
    # 환불 키워드가 있어도 법률 문의는 정책 답변을 만들지 않는다
    result = handle("환불 안 해주면 고소할 겁니다")
    assert result["escalate"] is True
    assert "7일" not in result["answer"]


# ── 예외 상황: 강한 불만
def test_angry_customer_gets_apology_and_escalation():
    result = handle("배송 언제 와요? 진짜 짜증나네요")
    assert result["escalate"] is True
    assert result["answer"].startswith("불편을 드려 죄송합니다.")


def test_apology_is_not_repeated():
    answer = mock_ai.ask("5일 지났는데 배송 안 와요 너무 화나요")
    assert answer.count("불편을 드려 죄송합니다.") == 1


# ── 입력 검사
@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_empty_input_is_rejected(text):
    assert backend.validate_inquiry(text) != ""


def test_too_long_input_is_rejected():
    assert "500자" in backend.validate_inquiry("가" * 501)
    assert backend.validate_inquiry("가" * 500) == ""


# ── 개인정보 마스킹 (Must 1)
def test_mask_phone_email_order():
    text = "주문번호 20261217001, 연락처 01012345678, 메일 kim@example.com"
    assert backend.mask_pii(text) == "주문번호 ***, 연락처 ***, 메일 ***"


def test_mask_card_number_and_spaced_phone():
    assert backend.mask_pii("카드 1234-5678-9012-3456") == "카드 ***"
    assert backend.mask_pii("전화 010 1234 5678") == "전화 ***"


def test_ai_never_receives_raw_pii(monkeypatch):
    received = []
    monkeypatch.setattr(mock_ai, "ask", lambda text: received.append(text) or "[기타][이관] 확인 필요")
    backend.handle_inquiry("010-9876-5432 번호로 환불 문의드려요")
    assert "9876" not in received[0]


# ── 응답 해석
def test_parse_answer_with_and_without_flag():
    flagged = backend.parse_answer("[배송][이관] 죄송합니다. (안내) (근거: 배송 정책 2조)")
    assert flagged == {"category": "배송", "answer": "죄송합니다. (안내)", "source": "배송 정책 2조", "escalate": True}
    plain = backend.parse_answer("[환불] 안내입니다. (근거: 환불 정책 1조)")
    assert plain["escalate"] is False


def test_unparseable_answer_is_escalated():
    assert backend.parse_answer("형식 없는 응답")["escalate"] is True


# ── 대화 기록 통계·CSV
def test_count_and_csv():
    messages = [
        {"role": "user", "content": "환불하고 싶어요", "category": "환불", "escalate": False},
        {"role": "assistant", "content": "수령 후 7일...", "category": "환불", "source": "환불 정책 1조", "escalate": False},
        {"role": "assistant", "content": "죄송합니다", "category": "배송", "source": "배송 정책 2조", "escalate": True},
    ]
    assert backend.count_by_category(messages) == {"배송": 1, "환불": 1, "교환": 0, "기타": 0}
    assert backend.count_escalated(messages) == 1
    csv_text = backend.to_csv(messages).decode("utf-8-sig")
    assert "환불 정책 1조" in csv_text and "필요" in csv_text
