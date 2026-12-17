"""화면 모듈 (Streamlit).

화면 구성: 사이드바(설정·필터·처리 현황·정확도) / AI 응답 영역(대화 기록·승인 버튼) / 결과·차트 영역 / 입력창
실행: streamlit run app.py
"""

import pandas as pd
import streamlit as st

import backend

st.set_page_config(page_title="문의 봇", page_icon="💬")
st.title("💬 문의 봇")
st.caption("쇼핑몰 고객 문의를 읽고, 답변 초안을 만들어 주는 상담원 보조 도구입니다.")
intro = st.container()  # 처음 오신 분을 위한 설명 (대화 기록 상태를 본 뒤 아래에서 채운다)

# 처음 오신 분이 눌러 볼 수 있는 예시 문의: (버튼 이름, 실제로 입력되는 문의)
SAMPLES = [
    ("🔒 개인정보가 섞인 환불 문의", "환불하고 싶어요. 010-1234-5678로 연락 주세요"),
    ("🚚 배송이 늦어요", "주문한 지 5일 지났는데 배송이 안 왔어요"),
    ("🎟️ 쿠폰 사용법", "쿠폰은 어떻게 쓰나요?"),
    ("👕 재입고 문의", "이 상품 재입고 되나요?"),
    ("🔑 비밀번호를 잊어버렸어요", "비번이 기억 안 나요"),
    ("⚠️ 화가 난 고객 (바로 이관)", "소비자원에 신고할 거예요"),
]

# 대화 기록은 session_state 에 저장 (화면이 다시 그려져도 유지)
if "messages" not in st.session_state:
    st.session_state.messages = []


def decide(message_id: str, action: str, text_key: str = "") -> None:
    """승인·보류·수정 버튼을 눌렀을 때 호출된다 (판단 로직은 backend 에 있다)."""
    new_text = st.session_state.get(text_key, "") if text_key else ""
    if not backend.apply_decision(st.session_state.messages, message_id, action, new_text):
        st.toast("빈 답변은 승인할 수 없습니다. 내용을 입력해 주세요.")


def use_sample(question: str) -> None:
    """예시 문의 버튼을 누르면 그 문의를 입력창에 친 것처럼 처리한다."""
    st.session_state.sample_prompt = question


@st.cache_data
def load_accuracy() -> dict:
    """정답이 있는 테스트 문의로 분류 정확도를 한 번만 측정한다 (기본 세트 + 새 표현 세트)."""
    return backend.evaluate_all()


# ── 입력창: 화면 맨 아래에 자동으로 붙음. 먼저 처리해야 이번 입력이 바로 화면에 반영된다.
prompt = st.chat_input("고객 문의를 입력하세요 (예: 배송 언제 와요?)")
if "sample_prompt" in st.session_state:
    prompt = st.session_state.pop("sample_prompt")
if prompt is not None:
    error = backend.validate_inquiry(prompt)
    if error:
        # 빈 입력·너무 긴 입력은 기록에 남기지 않고 안내만 한다
        st.warning(error)
    else:
        with st.spinner("답변 작성 중..."):
            result = backend.handle_inquiry(prompt)
        message_id = backend.new_message_id()  # 고객 문의와 답변 초안을 한 쌍으로 묶는다
        # 고객 문의는 마스킹된 문장만 저장한다
        st.session_state.messages.append({
            "id": message_id,
            "role": "user",
            "content": result["masked"],
            "category": result["category"],
            "escalate": result["escalate"],
            "was_masked": result["was_masked"],
        })
        st.session_state.messages.append({
            "id": message_id,
            "role": "assistant",
            "content": result["answer"],
            "category": result["category"],
            "source": result["source"],
            "escalate": result["escalate"],
            "status": backend.STATUS_PENDING,  # 상담원이 승인하기 전까지는 초안일 뿐이다
            "edited": False,
        })

messages = st.session_state.messages

# ── 처음 오신 분을 위한 설명: 대화가 없을 때는 펼쳐 두고, 쓰기 시작하면 접는다
with intro:
    with st.expander("ℹ️ 처음 오셨나요? 이 서비스는 이런 곳이에요", expanded=not messages):
        st.markdown(
            "**문의 봇**은 쇼핑몰에 들어온 **고객 문의를 대신 읽고 정리해 주는 상담원 보조 도구**입니다. "
            "같은 질문에 매번 같은 답을 쓰느라 시간이 부족한 쇼핑몰 상담원을 위해 만들었어요."
        )
        step1, step2, step3 = st.columns(3)
        step1.markdown("**① 문의 입력**  \n고객이 보낸 문의를 아래 입력창에 붙여 넣어요.")
        step2.markdown("**② 자동 정리**  \n개인정보를 가리고, 어떤 문의인지 분류하고, 규정에 맞는 답변 초안을 만들어요.")
        step3.markdown("**③ 상담원 승인**  \n초안을 승인·수정·보류해요. **자동으로 발송되지 않아요.**")

        st.markdown("**👇 직접 눌러 보세요** (입력창에 치지 않아도 바로 체험할 수 있어요)")
        for row_start in range(0, len(SAMPLES), 3):
            columns = st.columns(3)
            for column, (label, question) in zip(columns, SAMPLES[row_start:row_start + 3]):
                column.button(label, key=f"sample_{row_start}_{label}", help=f"입력되는 문의: {question}",
                              on_click=use_sample, args=(question,), use_container_width=True)

        st.markdown("**화면에 나오는 표시는 이런 뜻이에요**")
        st.markdown(
            "- 🔒 **개인정보가 마스킹되었습니다**: 전화번호·이메일·카드번호가 `***`로 가려졌다는 뜻이에요.\n"
            "- 📄 **근거**: 답변이 어느 규정에서 나왔는지 알려 줘요. 근거가 없으면 답을 만들지 않아요.\n"
            "- 🚨 **상담원 이관 필요**: 환불 분쟁·법률 문의·불만·배송 지연처럼 봇이 혼자 답하면 위험하거나 "
            "사람이 확인해야 하는 문의예요.\n"
            "- ✅ **승인 / ✏️ 수정 / ⏸ 보류**: 상담원이 초안을 확정하는 버튼이에요."
        )
        st.info(
            "시연용 서비스예요. 답변은 실제 AI가 아니라 키워드 규칙(Mock AI)으로 만들고, "
            "배송비·환불 기간 같은 규정은 가상 값입니다. 대화 기록은 새로고침하면 사라져요.",
            icon="💡",
        )

status_by_id = {m["id"]: m.get("status", backend.STATUS_PENDING) for m in messages if m["role"] == "assistant"}

# ── 사이드바: 필터, 처리 현황, 정확도, CSV 다운로드, 초기화
with st.sidebar:
    st.header("설정·필터")
    selected = st.multiselect("보여 줄 분류", backend.CATEGORIES, default=backend.CATEGORIES)
    only_escalated = st.checkbox("🚨 상담원 이관 필요만 보기", help="봇이 혼자 답하지 않고 사람에게 넘긴 문의만 모아 봅니다.")
    only_pending = st.checkbox("⏳ 승인 대기 중만 보기", help="아직 승인·보류하지 않은 답변 초안만 모아 봅니다.")

    st.subheader("처리 현황")
    counts = backend.count_status(messages)
    col1, col2, col3 = st.columns(3)
    col1.metric("대기", counts[backend.STATUS_PENDING])
    col2.metric("승인·이관", counts[backend.STATUS_APPROVED] + counts[backend.STATUS_ESCALATED])
    col3.metric("보류", counts[backend.STATUS_HELD])
    rate = backend.adoption_rate(messages)
    st.metric("초안 채택률 (수정 없이 승인)", "-" if rate is None else f"{rate:.0%}",
              help="승인한 초안 중 상담원이 고치지 않고 그대로 쓴 비율이에요. 높을수록 봇의 초안이 쓸 만하다는 뜻입니다.")
    st.metric("이관 필요 문의", f"{backend.count_escalated(messages)}건",
              help="봇이 직접 답하지 않고 상담원에게 넘긴 문의 수입니다.")

    accuracy = load_accuracy()
    basic, hard = accuracy["basic"], accuracy["hard"]
    with st.expander(f"📊 분류 정확도 (테스트 문의 {basic['total'] + hard['total']}건)"):
        st.markdown(f"**기본 테스트 {basic['total']}건**")
        st.metric("분류 정확도", f"{basic['intent_accuracy']:.0%}")
        st.metric("이관 판단 정확도", f"{basic['escalate_accuracy']:.0%}")
        goal_met = min(basic["intent_accuracy"], basic["escalate_accuracy"]) >= backend.TARGET_ACCURACY
        st.caption(f"목표 {backend.TARGET_ACCURACY:.0%} 이상 → {'✅ 달성' if goal_met else '❌ 미달'}")
        for category, stat in basic["per_intent"].items():
            st.caption(f"{category}: {stat['correct']}/{stat['total']}건 정답")

        st.markdown(f"**새 표현 테스트 {hard['total']}건** (사전에 없던 말투)")
        st.metric("분류 정확도 (새 표현)", f"{hard['intent_accuracy']:.0%}")
        st.caption("키워드 규칙은 처음 보는 말투에 약합니다. 못 알아듣는 문의는 '기타'로 분류돼 상담원에게 넘어갑니다.")
        for row in hard["wrong"]:
            st.caption(f"· {row['text']} → {row['predicted']} (정답 {row['expected']})")

    st.download_button(
        "대화 기록 CSV 다운로드",
        data=backend.to_csv(messages),
        file_name="inquiries.csv",
        mime="text/csv",
        disabled=not messages,
    )
    if st.button("대화 기록 지우기"):
        st.session_state.messages = []
        st.rerun()

# ── AI 응답 영역: 대화 기록 반복 표시 + 승인 버튼
chat_box = st.container(height=480)
with chat_box:
    shown = [
        m for m in messages
        if m["category"] in selected
        and (m["escalate"] or not only_escalated)
        and (status_by_id.get(m["id"]) == backend.STATUS_PENDING or not only_pending)
    ]
    if not shown:
        st.info("아직 대화가 없어요. 위의 예시 버튼을 누르거나, 아래 입력창에 고객 문의를 직접 입력해 보세요.")
    for message in shown:
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.write(message["content"])
                if message.get("was_masked"):
                    st.caption("🔒 개인정보가 마스킹되었습니다.")
                continue

            # 답변 초안
            mid = message["id"]
            status = message.get("status", backend.STATUS_PENDING)
            st.markdown(f"**[{message['category']}]** {message['content']}")
            if message.get("escalate"):
                st.markdown(":red-badge[🚨 상담원 이관 필요]")
            if message.get("source"):
                st.caption(f"📄 근거: {message['source']}")

            if status == backend.STATUS_PENDING:
                # 상담원이 승인해야 확정된다 (자동 발송 없음)
                approve_label = "👤 담당자에게 이관" if message.get("escalate") else "✅ 승인"
                left, right = st.columns(2)
                left.button(approve_label, key=f"approve_{mid}", on_click=decide, args=(mid, "approve"))
                right.button("⏸ 보류", key=f"hold_{mid}", on_click=decide, args=(mid, "hold"))
                with st.expander("✏️ 수정"):
                    st.text_area("답변 수정", value=message["content"], key=f"edit_{mid}", label_visibility="collapsed")
                    st.button("수정 저장 후 승인", key=f"edit_approve_{mid}",
                              on_click=decide, args=(mid, "edit_approve", f"edit_{mid}"))
            else:
                badge = {
                    backend.STATUS_APPROVED: ":green-badge[✅ 승인됨]",
                    backend.STATUS_ESCALATED: ":orange-badge[👤 담당자에게 이관됨]",
                    backend.STATUS_HELD: ":gray-badge[⏸ 보류]",
                }[status]
                st.markdown(badge + (" :blue-badge[✏️ 수정됨]" if message.get("edited") else ""))
                st.button("↩ 되돌리기", key=f"reset_{mid}", on_click=decide, args=(mid, "reset"))

# ── 결과·차트 영역: 분류별 문의 건수
st.subheader("분류별 문의 건수")
if messages:
    st.bar_chart(pd.Series(backend.count_by_category(messages), name="건수"))
else:
    st.caption("문의가 쌓이면 배송·환불·결제 등 분류별 건수가 여기에 막대 차트로 나타나요.")
