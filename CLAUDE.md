# 프로젝트 규칙
- Streamlit 앱. 실행: streamlit run app.py
- 파일 역할:
  app.py(화면), backend.py(데이터 처리), mock_ai.py(AI 응답)
- AI 응답은 반드시 mock_ai.ask() 만 호출한다.
  외부 API 호출 금지.
- 개인정보(전화번호·이메일·주문번호)는 backend.py에서 마스킹한 뒤에만 mock_ai.ask()에 넘긴다.
- 대화 기록·상태는 st.session_state 에 저장한다.
- 요구사항은 REQUIREMENTS.md 를 따른다.
- 테스트: python -m pytest
- 코드에 한국어 주석을 단다.
