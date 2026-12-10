"""Shared Streamlit gate for the single configured employee account."""
import os
import time

import streamlit as st
from dotenv import load_dotenv

from security.auth import check_login_rate_limit, clear_login_failures, record_login_failure, verify_credentials
from monitoring.events import record_event

load_dotenv()
SESSION_IDLE_SECONDS = int(os.getenv("SESSION_IDLE_SECONDS", "1800"))


def require_employee() -> dict:
    """Render the login form when needed and return the configured profile."""
    now = time.time()
    authenticated = bool(st.session_state.get("authenticated"))
    last_seen = st.session_state.get("last_activity_at", now)
    if authenticated and now - last_seen > SESSION_IDLE_SECONDS:
        st.session_state.clear()
        st.warning("Your session expired due to inactivity. Please sign in again.")
        authenticated = False

    if not authenticated:
        st.title("Nexora Login")
        st.caption("Sign in with the configured employee account.")
        with st.form("nexora_login", clear_on_submit=True):
            username = st.text_input("Username", max_chars=100)
            password = st.text_input("Password", type="password", max_chars=1024)
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            if not check_login_rate_limit("streamlit"):
                st.error("Too many failed login attempts. Wait a few minutes before trying again.")
            elif verify_credentials(username.strip(), password):
                st.session_state.authenticated = True
                st.session_state.employee = {
                    "username": os.getenv("DEMO_USERNAME", "").strip(),
                    "name": os.getenv("DEMO_NAME", "").strip(),
                    "employee_id": os.getenv("DEMO_EMPLOYEE_ID", "").strip(),
                    "department": os.getenv("DEMO_DEPARTMENT", "").strip(),
                    "logged_in": True,
                }
                st.session_state.last_activity_at = now
                clear_login_failures("streamlit")
                record_event("authentication_succeeded", channel="streamlit")
                st.rerun()
            else:
                record_login_failure("streamlit")
                record_event("authentication_failed", channel="streamlit")
                st.error("The username or password is incorrect.")
        st.stop()

    st.session_state.last_activity_at = now
    employee = st.session_state.get("employee", {"username": os.getenv("DEMO_USERNAME", "").strip()})
    with st.sidebar:
        st.caption(f"Signed in as **{employee.get('username', 'employee')}**")
        if st.button("Log out", key="nexora_logout"):
            st.session_state.clear()
            st.rerun()
    return employee
