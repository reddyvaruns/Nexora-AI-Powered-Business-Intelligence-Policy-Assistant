"""Streamlit entry point with one Nexora chat and a separate system monitor."""
import streamlit as st

st.set_page_config(page_title="Nexora", page_icon="🤖", layout="wide")

pages = {
    "Nexora": [st.Page("chat.py", title="Nexora", icon="🤖", default=True)],
    "System": [st.Page("pages/09_Monitoring.py", title="Monitoring", icon="📈")],
}
st.navigation(pages, position="sidebar").run()
