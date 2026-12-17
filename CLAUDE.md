# 프로젝트 규칙
- Streamlit 앱. 실행: streamlit run app.py
- 파일 역할:
  app.py(화면), backend.py(데이터 처리), mock_ai.py(AI 응답)
- AI 응답은 반드시 mock_ai.ask() 만 호출한다.
  외부 API 호출 금지.
- mock_ai.ask(text, delay=0.5) 는 {"intent", "answer", ...} 를 돌려주고,
  안에서 preprocess → classify → generate → postprocess 순서로 처리한다.
- 개인정보(전화번호·이메일·카드번호·주문번호)는 backend.py에서 마스킹한 뒤에만 mock_ai.ask()에 넘긴다.
- AI 오류·지연·빈 응답이 있어도 앱이 멈추지 않게 backend.handle_inquiry() 에서 막는다.
- 분류는 배송·환불·교환·주문취소·상품·결제·계정·기타. 새 분류나 키워드를 추가하면 eval_cases.py 의 정답 문의도 함께 추가한다.
  정답은 사람 기준으로 정하고, 코드 결과에 맞춰 고치지 않는다.
- 대화 기록·상태는 st.session_state 에 저장한다.
- 요구사항은 REQUIREMENTS.md 를 따른다.
- 테스트: python -m pytest (테스트에서는 delay=0 을 쓴다)
- 코드에 한국어 주석을 단다.
