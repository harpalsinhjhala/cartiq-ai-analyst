"""Streamlit chat UI.   streamlit run src/cartiq/ui/app.py"""

from __future__ import annotations

import uuid

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from cartiq.tools.charts import label
from cartiq.ui.backend import Backend, BackendError, get_backend

st.set_page_config(page_title="CartIQ", page_icon="🛒", layout="centered")


@st.cache_resource(show_spinner="Starting CartIQ...")
def load_backend() -> Backend:
    return get_backend()


@st.cache_data
def load_reference() -> tuple[dict, list[dict]]:
    backend = load_backend()
    return backend.schema(), backend.metrics()["definitions"]


def show_sidebar(schema: dict, metrics: list[dict]) -> bool:
    """Data model, metric definitions and the Show SQL switch."""
    with st.sidebar:
        show_sql = st.toggle("Show SQL", value=False)
        if st.button("New conversation", width="stretch"):
            st.session_state.clear()
            st.rerun()
        st.subheader("Metrics")
        for metric in metrics:
            with st.expander(metric["name"]):
                st.write(metric["description"])
                st.code(metric["sql"], language="sql", wrap_lines=True)
        st.subheader("Data model")
        for table in schema["tables"]:
            with st.expander(table["name"]):
                st.caption(f"{table['description']} Grain: {table['grain']}.")
                st.dataframe(pd.DataFrame(table["columns"]), hide_index=True)
    return show_sql


def show_answer(turn: dict, show_sql: bool) -> None:
    """One assistant message: text, charts, tables, SQL and feedback."""
    # Escape $ because Streamlit would read text between two of them as a formula.
    st.markdown(turn["answer"].replace("$", "\\$"))
    for number, chart in enumerate(turn["charts"]):
        st.plotly_chart(
            go.Figure(chart),
            theme=None,
            key=f"chart-{turn['request_id']}-{number}",
            config={"displaylogo": False},
        )
    for number, table in enumerate(turn["tables"]):
        show_table(table, f"{turn['request_id']}-{number}", expanded=not turn["charts"])
    if turn["sources"]:
        st.caption("Sources: " + ", ".join(turn["sources"]))
    if show_sql:
        for sql in turn["sql"]:
            st.code(sql, language="sql", wrap_lines=True)
        st.caption(f"{turn['latency_ms'] / 1000:.1f} s, {turn['retries']} SQL corrections")
    vote = st.feedback("thumbs", key=f"vote-{turn['request_id']}")
    if vote is not None and turn.get("vote") != vote:
        turn["vote"] = vote
        load_backend().feedback(turn["request_id"], bool(vote))


def show_table(table: dict, key: str, expanded: bool) -> None:
    df = pd.DataFrame(table["rows"], columns=table["columns"])
    if df.empty:
        return
    with st.expander(f"Data ({len(df)} rows)", expanded=expanded):
        st.dataframe(df.rename(columns=label), hide_index=True)
        st.download_button(
            "Download CSV", df.to_csv(index=False), "cartiq.csv", "text/csv", key=f"csv-{key}"
        )


def show_examples(examples: list[str]) -> str | None:
    """Clickable example questions, shown while the conversation is empty."""
    st.write("Ask a question about the business, or start with one of these:")
    columns = st.columns(2)
    for number, example in enumerate(examples):
        if columns[number % 2].button(example, key=f"example-{number}", width="stretch"):
            return example
    return None


def main() -> None:
    try:
        schema, metrics = load_reference()
    except BackendError as exc:
        st.error(str(exc))
        st.stop()
    domain = schema["domain"]
    show_sql = show_sidebar(schema, metrics)
    st.title(domain["assistant_name"])
    st.caption(f"AI analyst for {domain['name']}")

    turns = st.session_state.setdefault("turns", [])
    session_id = st.session_state.setdefault("session_id", uuid.uuid4().hex)
    typed = st.chat_input("Ask about " + domain["topics"])
    placeholder = st.empty()
    if not turns:
        with placeholder.container():
            typed = show_examples(domain["example_questions"]) or typed
    if typed:
        placeholder.empty()

    for turn in turns:
        with st.chat_message("user"):
            st.write(turn["question"])
        with st.chat_message("assistant"):
            show_answer(turn, show_sql)
    if not typed:
        return
    with st.chat_message("user"):
        st.write(typed)
    with st.chat_message("assistant"), st.spinner("Analysing..."):
        try:
            turn = load_backend().ask(typed, session_id)
        except BackendError as exc:
            st.error(str(exc))
            return
    turns.append({"question": typed, **turn})
    st.rerun()


main()
