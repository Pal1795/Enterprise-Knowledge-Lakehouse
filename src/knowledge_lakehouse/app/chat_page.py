"""Chat page for employees. Start it with `make app`."""

import os

import pandas as pd
import streamlit as st

from knowledge_lakehouse.ai.ollama import InvalidModelOutputError, ModelUnavailableError
from knowledge_lakehouse.assistant.engine import Answer, Assistant
from knowledge_lakehouse.assistant.factory import build_assistant
from knowledge_lakehouse.core.config import Settings
from knowledge_lakehouse.storage.paths import DataPaths

EXAMPLES = (
    "What is our refund policy for opened headphones?",
    "Which products had the most returns last month?",
    "Why are customers returning the X200 speaker?",
    "Can order 230456 still be refunded?",
    "How does our refund deadline compare with UK government guidance?",
    "What is the X200 speaker's return rate, and what does our policy say about faulty products?",
)


@st.cache_resource
def load_assistant(size: str) -> Assistant:
    settings = Settings.from_env()
    return build_assistant(DataPaths(settings.data_dir, size), settings.models)


def show_answer(answer: Answer) -> None:
    st.markdown(answer.text.replace("$", r"\$"))  # a pair of dollar signs would start a formula
    if not answer.citations and not answer.query:
        return
    with st.expander("Sources"):
        for hit in answer.citations:
            passage = hit.passage
            version = f", version {passage.version}" if passage.version else ""
            st.markdown(f"**{passage.title}**{version}, {passage.section} ({passage.location})")
            st.text(passage.text)
        if answer.query:
            st.markdown("**Company data**")
            st.code(answer.query.sql, language="sql", wrap_lines=True)
            st.dataframe(pd.DataFrame(answer.query.rows, columns=answer.query.columns), hide_index=True)


def ask(question: str, size: str) -> Answer:
    try:
        return load_assistant(size).answer(question)
    except (ModelUnavailableError, InvalidModelOutputError, FileNotFoundError) as error:
        return Answer(f"Something went wrong: {error}", found=False, route="error")


def main() -> None:
    size = os.environ.get("LAKEHOUSE_APP_SIZE", "full")
    st.set_page_config(page_title="Quillmark Assistant", page_icon=":material/forum:")
    st.title("Quillmark Assistant")
    st.caption(
        "Ask about company policies, sales, orders, returns and support tickets. Quillmark Electronics is a "
        "fictional company. Answers come from a small local model, so check the sources."
    )
    history: list[tuple[str, Answer]] = st.session_state.setdefault("history", [])

    with st.sidebar:
        st.subheader("Try a question")
        clicked = [example for example in EXAMPLES if st.button(example, width="stretch")]
        if st.button("Clear chat", type="tertiary"):
            history.clear()

    for question, answer in history:
        st.chat_message("user").write(question)
        with st.chat_message("assistant"):
            show_answer(answer)

    typed = st.chat_input("Ask a question")
    new_question = typed or (clicked[0] if clicked else None)
    if new_question:
        st.chat_message("user").write(new_question)
        with st.chat_message("assistant"):
            with st.spinner("Looking it up..."):
                answer = ask(new_question, size)
            show_answer(answer)
        history.append((new_question, answer))


if __name__ == "__main__":
    main()
