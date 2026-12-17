"""mock_ai · backend · app 테스트. 실행: python -m pytest

mock AI는 응답이 정해져 있어 테스트하기 좋다. 테스트에서는 delay=0 으로 지연을 없앤다.
"""

import time
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import backend
import eval_cases
import mock_ai

APP_PATH = str(Path(__file__).resolve().parent.parent / "app.py")


def handle(text):
    return backend.handle_inquiry(text, delay=0)


# ══ 최소 기준 (강의 6교시): 의도 분류, 빈 입력, 모르는 질문
def test_refund():
    assert mock_ai.ask("환불하고 싶어요", delay=0)["intent"] == "환불"


def test_empty():
    assert mock_ai.ask("   ", delay=0)["intent"] is None


def test_unknown():
    assert mock_ai.ask("안녕하세요", delay=0)["intent"] == "기타"


def test_ask_returns_intent_and_answer_keys():
    assert {"intent", "answer"} <= set(mock_ai.ask("환불하고 싶어요", delay=0))


def test_pipeline_steps():
    assert mock_ai.preprocess("  환불하고 싶어요  ") == "환불하고 싶어요"
    assert mock_ai.classify("환불하고 싶어요") == "환불"
    assert mock_ai.generate("환불", "환불하고 싶어요")["source"] == "환불 정책 1조"
    assert mock_ai.postprocess("답", 0) == "답"


def test_postprocess_delays_response():
    start = time.perf_counter()
    mock_ai.ask("환불하고 싶어요", delay=0.2)
    assert time.perf_counter() - start >= 0.2


# ══ REQUIREMENTS.md 의 AI 입력 → 출력 예시 3쌍
def test_example_1_delivery_delayed():
    # 5일 경과 → 규정을 그대로 읽지 않고 사과 + 상담원 확인으로 안내
    result = handle("주문한 지 5일 지났는데 배송이 안 왔어요")
    assert result["category"] == "배송"
    assert result["answer"].startswith("불편을 드려 죄송합니다.")
    assert "상담원 확인이 필요" in result["answer"]
    assert result["source"] == "배송 정책 2조"
    assert result["escalate"] is True


def test_example_2_refund_with_masking():
    result = handle("환불하고 싶어요. 010-1234-5678로 연락 주세요")
    assert result["masked"] == "환불하고 싶어요. ***로 연락 주세요"
    assert result["category"] == "환불"
    assert result["answer"] == "수령 후 7일 안에 마이페이지에서 신청할 수 있습니다."
    assert result["source"] == "환불 정책 1조"
    assert result["escalate"] is False


def test_example_3_exchange():
    result = handle("사이즈가 안 맞아서 교환할게요")
    assert result["category"] == "교환"
    assert result["answer"] == "수령 후 7일 안에 미착용 상품에 한해 교환 신청이 가능합니다."
    assert result["source"] == "교환 정책 1조"


# ══ 정상 흐름은 이관하지 않는다
def test_delivery_within_limit_gets_policy_answer():
    result = handle("배송 언제 와요? 주문한 지 2일 지났어요")
    assert result["escalate"] is False
    assert result["answer"].startswith("주문 후 2~3일 안에 출고")


# ══ 분류 규칙
def test_refund_has_priority_over_delivery():
    # PDF 시나리오: 배송 지연 + 환불 요청 → 민감한 환불로 분류
    assert mock_ai.classify("배송이 안 왔어요. 환불해 주세요") == "환불"


def test_unknown_inquiry_goes_to_etc_and_escalates():
    result = handle("영업시간이 어떻게 되나요?")
    assert result["category"] == "기타"
    assert result["escalate"] is True
    assert "담당자 확인 필요" in result["answer"]


# ══ 예외 상황: 경과 일수 해석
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


# ══ 예외 상황: 환불·교환 기한 초과
def test_refund_past_deadline_is_escalated():
    result = handle("받은 지 10일 지났는데 환불 되나요?")
    assert result["category"] == "환불"
    assert result["escalate"] is True
    assert "신청 기한" in result["answer"]


# ══ 예외 상황: 불량·파손
def test_defect_asks_for_photo_and_escalates():
    result = handle("받았는데 상품이 파손되어 있어요")
    assert result["category"] == "교환"
    assert result["escalate"] is True
    assert "사진" in result["answer"]
    assert result["source"] == "교환 정책 3조"


# ══ 예외 상황: 자동 결정 금지 (법률·개인정보·결제 취소)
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


# ══ 예외 상황: 강한 불만
def test_angry_customer_gets_apology_and_escalation():
    result = handle("배송 언제 와요? 진짜 짜증나네요")
    assert result["escalate"] is True
    assert result["answer"].startswith("불편을 드려 죄송합니다.")


def test_apology_is_not_repeated():
    result = handle("5일 지났는데 배송 안 와요 너무 화나요")
    assert result["answer"].count("불편을 드려 죄송합니다.") == 1


# ══ 입력 검사
@pytest.mark.parametrize("text", ["", "   ", "\n"])
def test_empty_input_is_rejected(text):
    assert backend.validate_inquiry(text) != ""


def test_too_long_input_is_rejected():
    assert "500자" in backend.validate_inquiry("가" * 501)
    assert backend.validate_inquiry("가" * 500) == ""


# ══ 개인정보 마스킹 (Must 1)
def test_mask_phone_email_order():
    text = "주문번호 20261217001, 연락처 01012345678, 메일 kim@example.com"
    assert backend.mask_pii(text) == "주문번호 ***, 연락처 ***, 메일 ***"


def test_mask_card_number_and_spaced_phone():
    assert backend.mask_pii("카드 1234-5678-9012-3456") == "카드 ***"
    assert backend.mask_pii("전화 010 1234 5678") == "전화 ***"


def test_ai_never_receives_raw_pii(monkeypatch):
    received = []

    def fake_ask(text, delay=0.5):
        received.append(text)
        return {"intent": "기타", "answer": "확인 필요"}

    monkeypatch.setattr(mock_ai, "ask", fake_ask)
    backend.handle_inquiry("010-9876-5432 번호로 환불 문의드려요", delay=0)
    assert "9876" not in received[0]


# ══ 장애 상황 (강의 7교시): 예외·긴 지연·빈 응답에도 앱이 멈추지 않는다
def test_ai_exception_is_handled(monkeypatch):
    def broken(answer, delay):
        raise TimeoutError("시간 초과")

    monkeypatch.setattr(mock_ai, "postprocess", broken)
    result = handle("환불하고 싶어요")
    assert result["answer"] == backend.ERROR_ANSWER
    assert result["escalate"] is True


def test_ai_too_slow_is_handled(monkeypatch):
    monkeypatch.setattr(backend, "AI_TIMEOUT_SECONDS", 0.05)
    monkeypatch.setattr(mock_ai, "postprocess", lambda answer, delay: time.sleep(0.5) or answer)
    start = time.perf_counter()
    result = handle("환불하고 싶어요")
    assert time.perf_counter() - start < 0.4  # 끝까지 기다리지 않는다
    assert result["answer"] == backend.ERROR_ANSWER


def test_ai_empty_answer_shows_retry_message(monkeypatch):
    monkeypatch.setattr(mock_ai, "postprocess", lambda answer, delay: "")
    result = handle("환불하고 싶어요")
    assert result["answer"] == backend.EMPTY_ANSWER
    assert result["escalate"] is True


def test_ai_malformed_response_is_handled(monkeypatch):
    monkeypatch.setattr(mock_ai, "ask", lambda text, delay=0.5: "형식이 다른 응답")
    assert handle("환불하고 싶어요")["answer"] == backend.ERROR_ANSWER


# ══ 대화 기록 통계·CSV
def test_count_and_csv():
    messages = [
        {"role": "user", "content": "환불하고 싶어요", "category": "환불", "escalate": False},
        {"role": "assistant", "content": "수령 후 7일...", "category": "환불", "source": "환불 정책 1조", "escalate": False},
        {"role": "assistant", "content": "죄송합니다", "category": "배송", "source": "배송 정책 2조", "escalate": True},
    ]
    assert backend.count_by_category(messages) == {**{c: 0 for c in backend.CATEGORIES}, "배송": 1, "환불": 1}
    assert backend.count_escalated(messages) == 1
    csv_text = backend.to_csv(messages).decode("utf-8-sig")
    assert "환불 정책 1조" in csv_text and "필요" in csv_text


# ══ 앱 통합 (강의 6교시 최소 기준): 오류 없이 실행, 질문하면 대화 기록이 늘어난다
def test_app_runs_and_history_grows():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    assert not at.exception
    assert len(at.session_state.messages) == 0

    at.chat_input[0].set_value("환불하고 싶어요").run()
    at.chat_input[0].set_value("배송 언제 와요?").run()
    assert not at.exception
    messages = at.session_state.messages
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]  # 두 대화가 모두 남음
    assert [m["category"] for m in messages if m["role"] == "assistant"] == ["환불", "배송"]


# ══ 분류 정확도 측정 (기획안 베타 목표: 85% 이상)
def test_accuracy_meets_target():
    report = backend.evaluate_accuracy()
    assert report["total"] >= 30  # 측정에 쓰는 문의가 충분한지
    assert report["intent_accuracy"] >= backend.TARGET_ACCURACY, report["wrong"]
    assert report["escalate_accuracy"] >= backend.TARGET_ACCURACY, report["wrong"]


def test_accuracy_cases_cover_every_category():
    report = backend.evaluate_accuracy()
    assert set(report["per_intent"]) == set(backend.CATEGORIES)


def test_accuracy_report_lists_wrong_cases():
    # 일부러 틀린 정답을 넣으면 틀린 문의로 보고된다
    report = backend.evaluate_accuracy([("환불하고 싶어요", "배송", False), ("환불하고 싶어요", "환불", False)])
    assert report["total"] == 2
    assert report["intent_accuracy"] == 0.5
    assert len(report["wrong"]) == 1 and report["wrong"][0]["expected"] == "배송"


def test_accuracy_run_does_not_send_raw_pii(monkeypatch):
    received = []
    monkeypatch.setattr(mock_ai, "ask", lambda text, delay=0.5: received.append(text) or {"intent": "환불", "escalate": False})
    backend.evaluate_accuracy([("환불해 주세요 010-1234-5678", "환불", False)])
    assert "5678" not in received[0]


# ══ 배송지 변경·다른 상품 (정확도 측정에서 찾아 고친 오분류)
def test_address_change_is_delivery_and_escalated():
    result = handle("배송지를 다른 주소로 바꾸고 싶어요")
    assert result["category"] == "배송"
    assert result["escalate"] is True
    assert result["source"] == "이관 기준: 배송지 변경"


def test_wrong_item_received_is_exchange():
    result = handle("다른 상품이 왔어요")
    assert result["category"] == "교환" and result["escalate"] is True


# ══ 상담원 승인 (apply_decision)
def make_draft(escalate=False, content="수령 후 7일 안에 신청할 수 있습니다."):
    return {"id": "m1", "role": "assistant", "content": content, "category": "환불",
            "source": "환불 정책 1조", "escalate": escalate, "status": backend.STATUS_PENDING, "edited": False}


def test_approve_sets_status():
    messages = [make_draft()]
    assert backend.apply_decision(messages, "m1", "approve") is True
    assert messages[0]["status"] == backend.STATUS_APPROVED


def test_approve_of_escalated_draft_becomes_escalation():
    messages = [make_draft(escalate=True)]
    backend.apply_decision(messages, "m1", "approve")
    assert messages[0]["status"] == backend.STATUS_ESCALATED


def test_hold_and_reset():
    messages = [make_draft()]
    backend.apply_decision(messages, "m1", "hold")
    assert messages[0]["status"] == backend.STATUS_HELD
    backend.apply_decision(messages, "m1", "reset")
    assert messages[0]["status"] == backend.STATUS_PENDING


def test_edit_approve_keeps_original_draft():
    messages = [make_draft()]
    assert backend.apply_decision(messages, "m1", "edit_approve", "수정한 답변입니다.") is True
    assert messages[0]["content"] == "수정한 답변입니다."
    assert messages[0]["original"] == "수령 후 7일 안에 신청할 수 있습니다."
    assert messages[0]["edited"] is True
    assert messages[0]["status"] == backend.STATUS_APPROVED


def test_edit_approve_with_unchanged_text_is_not_marked_edited():
    messages = [make_draft()]
    backend.apply_decision(messages, "m1", "edit_approve", "수령 후 7일 안에 신청할 수 있습니다.")
    assert messages[0]["edited"] is False and messages[0]["status"] == backend.STATUS_APPROVED


def test_edit_approve_rejects_empty_text():
    messages = [make_draft()]
    assert backend.apply_decision(messages, "m1", "edit_approve", "   ") is False
    assert messages[0]["status"] == backend.STATUS_PENDING


def test_decision_ignores_unknown_id_and_action():
    messages = [make_draft()]
    assert backend.apply_decision(messages, "없는id", "approve") is False
    assert backend.apply_decision(messages, "m1", "발송") is False
    assert messages[0]["status"] == backend.STATUS_PENDING


def test_status_counts_and_adoption_rate():
    a, b, c = make_draft(), make_draft(), make_draft()
    a["id"], b["id"], c["id"] = "a", "b", "c"
    messages = [a, b, c]
    assert backend.adoption_rate(messages) is None  # 아직 결정된 건이 없다
    backend.apply_decision(messages, "a", "approve")
    backend.apply_decision(messages, "b", "edit_approve", "다르게 고친 답변")
    backend.apply_decision(messages, "c", "hold")
    assert backend.count_status(messages) == {"대기": 0, "승인": 2, "이관": 0, "보류": 1}
    assert backend.adoption_rate(messages) == 0.5  # 승인 2건 중 수정 없이 승인 1건


def test_csv_includes_status_and_edit_flag():
    messages = [make_draft()]
    backend.apply_decision(messages, "m1", "edit_approve", "고친 답변")
    csv_text = backend.to_csv(messages).decode("utf-8-sig")
    assert "처리 상태" in csv_text and "승인" in csv_text and "수정됨" in csv_text


# ══ 앱: 승인 버튼을 실제로 눌러 본다
def _buttons(at, text):
    return [b for b in at.button if text in b.label]


def test_app_approve_button_changes_status():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    at.chat_input[0].set_value("환불하고 싶어요").run()
    assert at.session_state.messages[1]["status"] == backend.STATUS_PENDING
    _buttons(at, "✅ 승인")[0].click().run()
    assert not at.exception
    assert at.session_state.messages[1]["status"] == backend.STATUS_APPROVED
    assert _buttons(at, "✅ 승인") == []          # 승인 뒤에는 승인 버튼이 사라지고
    assert _buttons(at, "되돌리기") != []          # 되돌리기가 나타난다


def test_app_escalated_draft_has_escalation_button_and_hold():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    at.chat_input[0].set_value("소비자원에 신고할 거예요").run()
    assert _buttons(at, "✅ 승인") == []
    _buttons(at, "담당자에게 이관")[0].click().run()
    assert at.session_state.messages[1]["status"] == backend.STATUS_ESCALATED


def test_app_edit_and_approve_flow():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    at.chat_input[0].set_value("환불하고 싶어요").run()
    at.text_area[0].set_value("수령 후 7일 안에 마이페이지에서 신청해 주세요. 불편을 드려 죄송합니다.").run()
    _buttons(at, "수정 저장 후 승인")[0].click().run()
    draft = at.session_state.messages[1]
    assert draft["edited"] is True and draft["status"] == backend.STATUS_APPROVED
    assert draft["content"].endswith("죄송합니다.")


def test_app_hold_then_reset():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    at.chat_input[0].set_value("환불하고 싶어요").run()
    _buttons(at, "보류")[0].click().run()
    assert at.session_state.messages[1]["status"] == backend.STATUS_HELD
    _buttons(at, "되돌리기")[0].click().run()
    assert at.session_state.messages[1]["status"] == backend.STATUS_PENDING


def test_app_shows_accuracy_panel():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    assert not at.exception
    labels = [m.label for m in at.metric]
    assert "분류 정확도" in labels and "초안 채택률 (수정 없이 승인)" in labels


# ══ 자주 들어오는 문의 유형 (주문취소·상품·결제·계정)
@pytest.mark.parametrize("text, category, escalate", [
    ("주문 취소하고 싶어요", "주문취소", False),
    ("주문한 상품 옵션을 바꾸고 싶어요", "주문취소", False),
    ("이 상품 재입고 되나요?", "상품", False),
    ("사이즈 추천해 주세요", "상품", False),
    ("영수증 발급해 주세요", "결제", False),
    ("쿠폰은 어떻게 쓰나요?", "결제", False),
    ("결제가 계속 실패해요", "결제", True),
    ("비밀번호 찾기는 어떻게 해요?", "계정", False),
    ("회원가입 인증 문자가 안 와요", "계정", False),   # '안 와요'가 배송으로 가지 않는다
    ("회원 탈퇴하고 싶어요", "계정", True),
])
def test_common_inquiry_types(text, category, escalate):
    result = handle(text)
    assert result["category"] == category
    assert result["escalate"] is escalate


def test_each_new_category_has_a_policy_source():
    for text in ["주문 취소하고 싶어요", "이 상품 재입고 되나요?", "쿠폰은 어떻게 쓰나요?", "로그인이 안 돼요"]:
        assert handle(text)["source"] != ""


# ══ 세부 답변 (같은 분류 안에서 문의가 구체적일 때)
@pytest.mark.parametrize("text, keyword", [
    ("제주도인데 배송비가 더 붙나요?", "추가 배송비"),
    ("무료배송 기준이 얼마예요?", "5만 원 이상"),
    ("반품 배송비는 누가 내나요?", "왕복 배송비"),
    ("환불이 아직도 안 들어왔어요", "영업일 기준 3~5일"),
    ("이미 출고됐는데 주문 취소되나요?", "취소할 수 없습니다"),
    ("품절된 상품 다시 들어오나요?", "재입고 알림"),
    ("세금계산서 발행 가능한가요?", "세금계산서"),
    ("비밀번호 찾기는 어떻게 해요?", "비밀번호 찾기"),
    ("비번이 기억 안 나요", "비밀번호 찾기"),
])
def test_subtopic_answers(text, keyword):
    assert keyword in handle(text)["answer"]


def test_not_yet_shipped_cancel_gets_default_answer():
    # '출고 전'은 이미 출고된 경우가 아니다
    assert "직접 취소" in handle("아직 출고 전인데 취소할 수 있나요?")["answer"]


def test_delay_overrides_subtopic():
    result = handle("제주도인데 배송 시킨 지 5일 지났어요")
    assert result["escalate"] is True and "상담원 확인이 필요" in result["answer"]


# ══ 우선 표현: 키워드 충돌 방지
def test_card_payment_cancel_is_payment_not_order_cancel():
    result = handle("카드 결제 취소해 주세요")
    assert result["category"] == "결제" and result["escalate"] is True


def test_refund_keyword_wins_over_priority_phrase():
    assert mock_ai.classify("환불해 주세요. 카드 취소로 처리되나요?") == "환불"


def test_size_question_is_not_exchange():
    assert mock_ai.classify("사이즈 추천해 주세요") == "상품"
    assert mock_ai.classify("사이즈가 안 맞아서 교환할게요") == "교환"


# ══ 배송 사고
@pytest.mark.parametrize("text", ["배송 완료라고 뜨는데 물건이 없어요", "택배가 분실된 것 같아요"])
def test_delivery_accident_is_escalated(text):
    result = handle(text)
    assert result["category"] == "배송"
    assert result["escalate"] is True
    assert result["source"] == "이관 기준: 배송 사고"


# ══ 정확도: 새 표현 세트는 정직하게 따로 측정하고, 모르면 안전하게 이관한다
def test_hard_set_is_reported_separately():
    report = backend.evaluate_all()
    assert report["basic"]["total"] == len(eval_cases.CASES)
    assert report["hard"]["total"] == len(eval_cases.HARD_CASES)
    assert report["hard"]["total"] >= 10


def test_unrecognised_inquiries_always_escalate():
    # 분류하지 못해 '기타'가 된 문의는 항상 상담원에게 넘어간다 (틀려도 안전한 방향)
    for text, _, _ in eval_cases.CASES + eval_cases.HARD_CASES:
        result = mock_ai.ask(backend.mask_pii(text), delay=0)
        if result["intent"] == "기타":
            assert result["escalate"] is True, text


# ══ 처음 오신 분을 위한 설명
def test_app_first_visit_shows_open_guide_with_samples():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    assert not at.exception
    guide = [e for e in at.expander if "처음 오셨나요" in e.label]
    assert guide and guide[0].proto.expanded is True          # 처음에는 펼쳐져 있다
    assert len([b for b in at.button if b.label.startswith(("🔒", "🚚", "🎟️", "👕", "🔑", "⚠️"))]) == 6
    page_text = " ".join(m.value for m in at.markdown)
    assert "상담원 보조 도구" in page_text and "자동으로 발송되지 않아요" in page_text
    assert any("Mock AI" in i.value for i in at.info)         # 가짜 AI·가상 규정임을 밝힌다


def test_app_sample_button_runs_the_inquiry_and_collapses_guide():
    at = AppTest.from_file(APP_PATH, default_timeout=30).run()
    [b for b in at.button if b.label.startswith("🔒")][0].click().run()
    assert not at.exception
    messages = at.session_state.messages
    assert messages[0]["content"] == "환불하고 싶어요. ***로 연락 주세요"   # 예시 문의도 마스킹된다
    assert messages[1]["category"] == "환불"
    guide = [e for e in at.expander if "처음 오셨나요" in e.label]
    assert guide[0].proto.expanded is False                    # 쓰기 시작하면 접힌다
