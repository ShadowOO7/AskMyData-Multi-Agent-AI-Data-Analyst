"""Public demo with optional private deployment authentication."""

import os

from time import monotonic
import streamlit as st
from app.providers import secrets_store
from app.security import Busy, authorized, login_attempts


def logout():
    st.session_state.clear()


def sign_in():
    ss = st.session_state
    token = ss.pop("credential", "")
    try:
        login_attempts.take()
    except Busy:
        ss.warning = "Too many attempts. Wait a minute."
        return
    if authorized("UI", token):
        ss.role = "UI"
    elif authorized("POSTGRES", token):
        ss.role = "POSTGRES"
    else:
        ss.warning = "Invalid access token."
        return
    ss.last_seen = monotonic()


def session_role():
    secrets_store()  # Load Streamlit root-level access tokens into the environment.
    ss = st.session_state
    now = monotonic()
    private = os.getenv("ASKMYDATA_PRIVATE", "").lower() in {"1", "true", "yes"}
    if ss.get("private") != private or now - ss.get("last_seen", now) >= 1800:
        logout()
        ss.private = private
    if not private:
        ss.last_seen = now
        expire_idle()
        return "PUBLIC"
    if "role" not in ss:
        with st.form("signin", clear_on_submit=True):
            st.text_input(
                "Access token", type="password", key="credential", max_chars=256
            )
            st.form_submit_button("Sign in", on_click=sign_in)
        if "warning" in ss:
            st.error(ss.pop("warning"))
        st.stop()
    ss.last_seen = now
    expire_idle()
    st.sidebar.button("Sign out", on_click=logout)
    return ss.role


@st.fragment(run_every=60)
def expire_idle():
    if monotonic() >= st.session_state.get("expires", float("inf")):
        logout()
        st.rerun()
    if monotonic() - st.session_state.get("last_seen", 0) >= 1800:
        logout()
        st.rerun()
