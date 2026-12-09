# app.py
#
# The web UI: ask about one device's conversations and see the answer with the
# excerpts it cites and whether it passed the checks. Talks only to the assistant API.
##

# =============================================================================
# REFERENCES
# =============================================================================
# [0] Streamlit chat elements: https://docs.streamlit.io/develop/api-reference/chat
# [1] Streamlit session state: https://docs.streamlit.io/develop/api-reference/caching-and-state/st.session_state

import hmac
import os

import requests
import streamlit as st

ASSISTANT_URL = os.environ.get("ASSISTANT_URL", "http://assistant:8200").rstrip("/")
UI_PASSWORD = os.environ.get("UI_PASSWORD", "")      # set it whenever the UI is reachable from outside
TIMEOUT_SECONDS = 120
NOTICE = ("Recordings also catch people who never agreed to be recorded. Answers come only from this "
          "device's transcripts, cite the excerpts they use, and have contact details removed.")


def get_devices():
    """
    Helper method for reading the devices and providers from the assistant.

    :return: Either error message in case of failure or the response dict in case of success.
    """
    try:
        response = requests.get(f"{ASSISTANT_URL}/v1/devices", timeout=10)
        response.raise_for_status()
        return None, response.json()
    except (requests.RequestException, ValueError) as e:
        return f"the assistant is not reachable: {e}", None


def ask(device_id, question, provider):
    """
    Helper method for asking the assistant one question.

    :return: Either error message in case of failure or the answer dict in case of success.
    """
    try:
        response = requests.post(f"{ASSISTANT_URL}/v1/ask", timeout=TIMEOUT_SECONDS,
                                 json={"device_id": device_id, "question": question, "provider": provider})
        body = response.json()
    except (requests.RequestException, ValueError) as e:
        return f"the assistant is not reachable: {e}", None
    if response.status_code != 200:
        return body.get("error", f"error {response.status_code}"), None
    return None, body


def show_answer(body):
    """
    Helper method for drawing one answer: the text, the check result, and the cited excerpts.

    :param body: The assistant's answer dict
    :return: None
    """
    st.markdown(body["answer"])
    if body["verified"]:
        st.caption(f"✅ Checked: citations and quotes match the excerpts · {body['provider']} · {body['route']}"
                   + (" · rewritten once" if body["attempts"] > 1 else ""))
    else:
        st.warning("Not verified: " + "; ".join(body["problems"]))

    for source in body["sources"]:
        if "table" in source:
            with st.expander("The conversations table it used"):
                st.text(source["table"])
        elif source["cited"]:
            with st.expander(f"[{source['n']}] {source['day']} {source['time']} UTC"):
                st.write(source["text"])
    others = [s for s in body["sources"] if "table" not in s and not s["cited"]]
    if others:
        with st.expander(f"{len(others)} other excerpts it was given"):
            for s in others:
                st.markdown(f"**[{s['n']}] {s['day']} {s['time']} UTC** (distance {s['distance']})")
                st.write(s["text"])


def check_password():
    """
    Helper method for the password gate, when UI_PASSWORD is set.

    :return: True once the right password was entered
    """
    if not UI_PASSWORD or st.session_state.get("signed_in"):
        return True
    password = st.text_input("Password", type="password")
    if password and hmac.compare_digest(password, UI_PASSWORD):
        st.session_state.signed_in = True
        st.rerun()
    elif password:
        st.error("Wrong password")
    return False


def main():
    """
    Main entry point: one page, the device and model on the side, the chat in the middle.
    """
    st.set_page_config(page_title="Conversation assistant", page_icon="🎧")
    st.title("Ask about your conversations")
    if not check_password():
        return
    st.info(NOTICE)

    # pick a device and a model
    error, info = get_devices()
    if error:
        st.error(error)
        return
    if not info["devices"]:
        st.warning("No conversations are indexed yet.")
        return
    if not info["providers"]:
        st.warning("No model is set up: add OPENAI_API_KEY or ANTHROPIC_API_KEY to .env.")
        return
    with st.sidebar:
        device_id = st.selectbox("Device", [d["device_id"] for d in info["devices"]],
                                 format_func=lambda d: f"Device {d}")
        compare = len(info["providers"]) > 1 and st.toggle("Ask both models")
        provider = None if compare else st.radio(
            "Model", info["providers"], index=info["providers"].index(info["default_provider"]),
            format_func=lambda p: {"claude": "Claude", "openai": "OpenAI"}.get(p, p))
        if st.button("Clear chat"):
            st.session_state.chats = {}

    # [1] each device keeps its own chat
    chats = st.session_state.setdefault("chats", {})
    chat = chats.setdefault(device_id, [])
    for turn in chat:
        with st.chat_message(turn["role"]):
            show_turn(turn)

    # [0] a new question
    question = st.chat_input("e.g. What did they plan for Mom's birthday dinner?")
    if not question:
        return
    chat.append({"role": "user", "text": question})
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"), st.spinner("Searching the transcripts..."):
        answers = []
        for p in (info["providers"] if compare else [provider]):
            error, body = ask(device_id, question, p)
            answers.append({"provider": p, "error": error, "body": body})
        turn = {"role": "assistant", "answers": answers}
        show_turn(turn)
    chat.append(turn)


def show_turn(turn):
    """
    Helper method for drawing a past or new turn: a question, or one answer per model.

    :param turn: {"role": "user", "text": ...} or {"role": "assistant", "answers": [...]}
    :return: None
    """
    if turn["role"] == "user":
        st.markdown(turn["text"])
        return
    columns = st.columns(len(turn["answers"]))
    for column, answer in zip(columns, turn["answers"]):
        with column:
            if len(turn["answers"]) > 1:
                st.subheader({"claude": "Claude", "openai": "OpenAI"}.get(answer["provider"], answer["provider"]))
            if answer["error"]:
                st.error(answer["error"])
            else:
                show_answer(answer["body"])


if __name__ == "__main__":
    main()

### EOF
