import hmac
import streamlit as st
from openai import OpenAI

# 페이지 기본 설정 (모바일 화면 최적화)
st.set_page_config(page_title="나만의 AI 토론방", page_icon="🎙️", layout="centered")

# ==========================================
# 1. 비밀번호 보안 잠금 (나만 쓰기)
# ==========================================
def check_password():
    if st.session_state.get("authenticated", False):
        return True

    st.title("🔒 나만의 AI 토론방")
    st.caption("허가된 사용자만 접근할 수 있습니다.")
    pwd = st.text_input("접속 비밀번호를 입력하세요", type="password")

    # Streamlit Secrets에 설정한 비밀번호(없으면 기본값 1234)와 비교
    correct_pwd = st.secrets.get("APP_PASSWORD", "1234")

    if st.button("입장하기", use_container_width=True):
        if hmac.compare_digest(pwd, str(correct_pwd)):
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("비밀번호가 일치하지 않습니다.")
    return False

if not check_password():
    st.stop()

# ==========================================
# 2. 기본 AI 패널 설정 (OpenRouter 모델 ID)
# ==========================================
DEFAULT_AGENTS = {
    "Gemini (균형·종합)": {
        "model": "google/gemini-2.5-flash",
        "avatar": "🔵",
        "persona": "폭넓은 시각으로 핵심 쟁점을 짚고 균형 잡힌 의견을 내는 분석가",
        "enabled": True,
    },
    "Claude (논리·반박)": {
        "model": "anthropic/claude-3.7-sonnet",
        "avatar": "🟠",
        "persona": "앞선 발언의 허점을 파고들며 치밀하게 논리를 전개하는 비평가",
        "enabled": True,
    },
    "Grok (직설·트렌드)": {
        "model": "x-ai/grok-3-mini",
        "avatar": "⚫",
        "persona": "눈치 보지 않고 직설적이고 현실적인 시각을 던지는 독설가",
        "enabled": True,
    },
    "Perplexity (팩트·근거)": {
        "model": "perplexity/sonar",
        "avatar": "🟢",
        "persona": "실제 사례, 데이터, 팩트체크를 바탕으로 근거를 제시하는 검증가",
        "enabled": True,
    },
    "Hermes (비검열·날것)": {
        "model": "nousresearch/hermes-3-llama-3.1-70b",
        "avatar": "🟣",
        "persona": "도덕적 설교나 회피 없이 가장 본질적이고 거침없는 반론을 제기하는 자유 사상가",
        "enabled": True,
    },
}

# 세션 상태 초기화
if "debate_history" not in st.session_state:
    st.session_state["debate_history"] = []  # [{"speaker": ..., "avatar": ..., "content": ...}]
if "current_topic" not in st.session_state:
    st.session_state["current_topic"] = ""

# ==========================================
# 3. 사이드바: AI 패널 및 토론 설정
# ==========================================
with st.sidebar:
    st.header("⚙️ 토론방 설정")

    # Secrets에서 API 키 자동 로드 (없으면 직접 입력)
    secret_api_key = st.secrets.get("OPENROUTER_API_KEY", "")
    api_key = st.text_input(
        "OpenRouter API Key",
        value=secret_api_key,
        type="password",
        help="Secrets에 등록해 두면 매번 입력하지 않아도 됩니다.",
    )

    rounds = st.slider("토론 라운드 수", min_value=1, max_value=5, value=2)
    length_mode = st.selectbox(
        "발언 길이",
        ["핵심만 간결하게 (3~4문장)", "적당히 상세하게 (1~2문단)", "제한 없음 (심층 토론)"],
        index=0,
    )
    use_moderator = st.checkbox("마지막에 사회자(GPT) 최종 요약 추가", value=True)

    st.divider()
    st.subheader("🤖 참여 AI 선택")

    active_agents = []
    for name, info in DEFAULT_AGENTS.items():
        checked = st.checkbox(f"{info['avatar']} {name}", value=info["enabled"])
        with st.expander(f"모델 ID 수정 ({name.split()[0]})"):
            custom_model = st.text_input(
                "OpenRouter 모델 ID",
                value=info["model"],
                key=f"model_{name}",
            )
        if checked:
            active_agents.append(
                {
                    "name": name,
                    "model": custom_model.strip(),
                    "avatar": info["avatar"],
                    "persona": info["persona"],
                }
            )

    if st.button("🗑️ 대화 내용 초기화", use_container_width=True):
        st.session_state["debate_history"] = []
        st.session_state["current_topic"] = ""
        st.rerun()

# ==========================================
# 4. API 호출 및 스트리밍 함수
# ==========================================
def stream_response(client, model_id, messages):
    stream = client.chat.completions.create(
        model=model_id,
        messages=messages,
        temperature=0.75,
        stream=True,
    )
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            yield chunk.choices[0].delta.content

def build_prompt_for_agent(agent, topic, history, length_guide):
    system_prompt = (
        f"당신은 다자간 AI 토론에 참여한 '{agent['name']}'입니다.\n"
        f"성향/역할: {agent['persona']}\n"
        f"규칙:\n"
        f"1. 주제와 이전 발언자들의 의견을 정확히 읽고, 다른 AI의 이름을 언급하며 동의하거나 날카롭게 반박하세요.\n"
        f"2. 'AI로서 중립을 지키겠습니다' 같은 뻔한 서론이나 설교조 말투는 절대 쓰지 마세요.\n"
        f"3. 분량 지침: {length_guide}\n"
        f"4. 반드시 자연스러운 한국어로 답변하세요."
    )

    transcript = f"[토론 주제]: {topic}\n\n"
    if history:
        transcript += "[지금까지의 토론 기록]:\n"
        for item in history:
            transcript += f"- {item['speaker']}: {item['content']}\n\n"
        transcript += f"이제 {agent['name']}의 차례입니다. 앞선 발언들을 반영해 의견을 말하세요."
    else:
        transcript += f"첫 번째 발언자입니다. {agent['name']}의 관점에서 주제에 대한 첫 의견을 제시하세요."

    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": transcript},
    ]

def run_debate_rounds(client, agents, topic, num_rounds, length_guide, add_summary):
    for r in range(1, num_rounds + 1):
        st.markdown(f"#### 🔄 라운드 {r}")
        for agent in agents:
            with st.chat_message(agent["name"], avatar=agent["avatar"]):
                st.markdown(f"**{agent['name']}**")
                try:
                    msgs = build_prompt_for_agent(
                        agent, topic, st.session_state["debate_history"], length_guide
                    )
                    reply = st.write_stream(stream_response(client, agent["model"], msgs))
                    st.session_state["debate_history"].append(
                        {
                            "speaker": agent["name"],
                            "avatar": agent["avatar"],
                            "content": reply,
                        }
                    )
                except Exception as e:
                    st.warning(f"{agent['name']} 호출 실패 (모델 ID 또는 잔액 확인): {e}")

    if add_summary and st.session_state["debate_history"]:
        st.markdown("#### 📋 사회자 최종 정리")
        with st.chat_message("사회자 (GPT)", avatar="⚖️"):
            st.markdown("**사회자 (GPT-4o-mini)**")
            transcript = "\n".join(
                [f"- {h['speaker']}: {h['content']}" for h in st.session_state["debate_history"]]
            )
            mod_msgs = [
                {
                    "role": "system",
                    "content": "당신은 토론 사회자입니다. 각 AI의 핵심 주장, 가장 치열했던 대립점, 그리고 결론을 한국어로 깔끔하게 요약하세요.",
                },
                {
                    "role": "user",
                    "content": f"주제: {topic}\n\n토론 내역:\n{transcript}",
                },
            ]
            try:
                summary = st.write_stream(
                    stream_response(client, "openai/gpt-4o-mini", mod_msgs)
                )
                st.session_state["debate_history"].append(
                    {
                        "speaker": "사회자 (GPT)",
                        "avatar": "⚖️",
                        "content": summary,
                    }
                )
            except Exception as e:
                st.warning(f"사회자 요약 실패: {e}")

# ==========================================
# 5. 메인 화면 UI
# ==========================================
st.title("🎙️ 5인 AI 자동 토론방")

# 기존 대화 기록 출력
for msg in st.session_state["debate_history"]:
    with st.chat_message(msg["speaker"], avatar=msg["avatar"]):
        st.markdown(f"**{msg['speaker']}**")
        st.markdown(msg["content"])

# 새 토론 시작 입력창
if not st.session_state["debate_history"]:
    topic_input = st.text_area(
        "토론 주제를 입력하세요",
        placeholder="예: AI가 인간의 일자리를 대체할 때 기본소득제는 현실적인 대안인가?",
        height=100,
    )
    if st.button("🚀 토론 시작", type="primary", use_container_width=True):
        if not api_key:
            st.error("사이드바 또는 Secrets에 OpenRouter API Key를 입력해 주세요.")
        elif not topic_input.strip():
            st.warning("토론 주제를 입력해 주세요.")
        elif len(active_agents) < 2:
            st.warning("최소 2개 이상의 AI를 선택해 주세요.")
        else:
            st.session_state["current_topic"] = topic_input.strip()
            client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=api_key)
            run_debate_rounds(
                client,
                active_agents,
                st.session_state["current_topic"],
                rounds,
                length_mode,
                use_moderator,
            )
            st.rerun()

# 토론 진행 후: 사용자 난입(추가 질문) 및 결과 저장
else:
    st.divider()
    user_interjection = st.chat_input("토론에 직접 난입하기 (추가 반론이나 새 질문 입력)")
    if user_interjection:
        st.session_state["debate_history"].append(
            {"speaker": "나 (진행자)", "avatar": "🧑", "content": user_interjection}
        )
        with st.chat_message("나 (진행자)", avatar="🧑"):
            st.markdown("**나 (진행자)**")
            st.markdown(user_interjection)

        client = OpenAI(base_url="https://openrouter.ai/api/v1", api_key=api_key)
        # 난입 후 1라운드 추가 진행
        run_debate_rounds(
            client,
            active_agents,
            st.session_state["current_topic"],
            1,
            length_mode,
            False,
        )
        st.rerun()

    # 텍스트 파일로 저장 버튼
    full_text = f"주제: {st.session_state['current_topic']}\n" + "=" * 40 + "\n\n"
    for h in st.session_state["debate_history"]:
        full_text += f"[{h['speaker']}]\n{h['content']}\n\n"

    st.download_button(
        label="💾 토론 전체 내용 파일로 저장 (.txt)",
        data=full_text.encode("utf-8"),
        file_name="ai_debate_result.txt",
        mime="text/plain",
        use_container_width=True,
    )