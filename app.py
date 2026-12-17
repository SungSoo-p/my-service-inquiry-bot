"""화면 모듈 (Streamlit).

화면 구성: 사이드바(설정·필터) / AI 응답 영역(대화 기록) / 결과·차트 영역 / 입력창
실행: streamlit run app.py
"""

import pandas as pd
import streamlit as st

import backend

st.set_page_config(page_title="문의 봇", page_icon="💬")
st.title("💬 문의 봇")
st.caption("개인정보를 가린 뒤 배송·환불·교환으로 분류하고, 근거가 붙은 답변 초안을 보여 줍니다.")

# 대화 기록은 session_state 에 저장 (화면이 다시 그려져도 유지)
if "messages" not in st.session_state:
    st.session_state.messages = []

# ── 입력창: 화면 맨 아래에 자동으로 붙음. 먼저 처리해야 이번 입력이 바로 화면에 반영된다.
prompt = st.chat_input("고객 문의를 입력하세요")
if prompt is not None:
    error = backend.validate_inquiry(prompt)
    if error:
        # 빈 입력·너무 긴 입력은 기록에 남기지 않고 안내만 한다
        st.warning(error)
    else:
        with st.spinner("답변 작성 중..."):
            result = backend.handle_inquiry(prompt)
        # 고객 문의는 마스킹된 문장만 저장한다
        st.session_state.messages.append({
            "role": "user",
            "content": result["masked"],
            "category": result["category"],
            "escalate": result["escalate"],
            "was_masked": result["was_masked"],
        })
        st.session_state.messages.append({
            "role": "assistant",
            "content": result["answer"],
            "category": result["category"],
            "source": result["source"],
            "escalate": result["escalate"],
        })

messages = st.session_state.messages

# ── 사이드바: 분류 필터, 이관 필터, CSV 다운로드, 초기화
with st.sidebar:
    st.header("설정·필터")
    selected = st.multiselect("보여 줄 분류", backend.CATEGORIES, default=backend.CATEGORIES)
    only_escalated = st.checkbox("🚨 상담원 이관 필요만 보기")
    st.metric("이관 필요 문의", f"{backend.count_escalated(messages)}건")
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

# ── AI 응답 영역: 대화 기록 반복 표시
chat_box = st.container(height=350)
with chat_box:
    shown = [
        m for m in messages
        if m["category"] in selected and (m["escalate"] or not only_escalated)
    ]
    if not shown:
        st.info("아직 표시할 문의가 없습니다. 아래 입력창에 고객 문의를 넣어 보세요.")
    for message in shown:
        with st.chat_message(message["role"]):
            if message["role"] == "user":
                st.write(message["content"])
                if message.get("was_masked"):
                    st.caption("🔒 개인정보가 마스킹되었습니다.")
            else:
                st.markdown(f"**[{message['category']}]** {message['content']}")
                if message.get("escalate"):
                    st.markdown(":red-badge[🚨 상담원 이관 필요]")
                if message.get("source"):
                    st.caption(f"📄 근거: {message['source']}")

# ── 결과·차트 영역: 분류별 문의 건수
st.subheader("분류별 문의 건수")
counts = backend.count_by_category(messages)
st.bar_chart(pd.Series(counts, name="건수"))
