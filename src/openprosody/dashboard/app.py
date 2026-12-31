"""Streamlit view for previewing and confirming a local run."""

from pathlib import Path

import streamlit as st

from openprosody.eval import evaluate
from openprosody.workflow import resolve_run, run_confirmed, summary


def main() -> None:
    st.set_page_config(page_title="openProsody")
    st.title("openProsody")
    source = st.text_input("Recipe file")
    offline = st.checkbox("Offline", value=True)
    cache_path = st.text_input("Cache directory", value="runs/cache")

    def resolve():
        if not source.strip():
            raise ValueError("Enter a recipe path.")
        return resolve_run(Path(source).expanduser(), offline=offline)

    if st.button("Preview plan"):
        st.session_state.pop("preview", None)
        try:
            st.session_state.preview = (summary(resolve()), str(Path(cache_path).expanduser().resolve()))
        except (ValueError, OSError) as error:
            st.error(str(error))
    if "preview" in st.session_state:
        plan, confirmed_cache = st.session_state.preview
        st.write(f"Maximum outbound calls: {plan['max_paid_calls']}")
        st.json(plan, expanded=False)
        if st.button("Run"):
            try:
                if str(Path(cache_path).expanduser().resolve()) != confirmed_cache:
                    raise ValueError("Cache changed after preview. Preview the new plan before running.")
                result = run_confirmed(resolve, plan["plan_hash"], Path(confirmed_cache))
                unit = "turns" if result.get("kind") == "dialogue" else "clips"
                st.success(f"Wrote {len(result[unit])} {unit}.")
                st.json(result if unit == "turns" else evaluate(result), expanded=False)
            except (ValueError, OSError) as error:
                st.error(str(error))


main()
