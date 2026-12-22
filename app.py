from datetime import date

import pandas as pd
import streamlit as st

import core

st.set_page_config(page_title="Health Care", page_icon="🩺", layout="wide")
st.title("Health Care")
st.caption("Descriptive analytics for pre-anonymized clinical data. Do not import names, SSNs or other identifiers.")

if not st.session_state.get("user"):
    new = not core.has_user()
    with st.form("auth"):
        st.subheader("Create the Data Analyst account" if new else "Log in")
        name = st.text_input("Name")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Create account" if new else "Log in"):
            try:
                if new:
                    core.sign_up(name, password)
                if not core.log_in(name, password):
                    raise ValueError("Wrong name or password.")
                st.session_state.user = name
                st.rerun()
            except ValueError as e:
                st.error(str(e))
    st.stop()

with st.sidebar:
    st.header("Import data")
    start = st.date_input("From", date(2025, 1, 1))
    end = st.date_input("To", date.today())
    codes = st.text_input("Disease codes (comma separated, blank for all)")
    if st.button("Import healthcare data"):
        try:
            df = core.extract(start, end, codes.split(","))
            core.save(df, f"import {start} to {end}, codes={codes or 'all'}")
            st.success(f"Imported {len(df)} rows.")
        except Exception as e:
            st.error(f"Import failed: {e}")
    if st.button("Log out"):
        st.session_state.clear()
        st.rerun()

rows = core.datasets()
if not rows:
    st.info("No data yet. Use “Import healthcare data” in the sidebar.")
    st.stop()

st.dataframe(pd.DataFrame(rows, columns=["ID", "Type", "Parent ID", "Note", "Version"]), hide_index=True)
ids = [r[0] for r in rows]
ds = st.selectbox("Working dataset", ids, index=len(ids) - 1, format_func=lambda i: f"Dataset #{i}")
tabs = st.tabs(["Data", "Clean", "Analyze", "Visualize", "Export", "Remove"])
try:
    df = core.load(ds)
    with tabs[0]:
        st.write(f"{len(df)} rows")
        st.dataframe(df.head(200))
    with tabs[1]:
        missing = st.radio("Missing values", ["keep", "drop", "fill"], horizontal=True)
        normalize = st.checkbox("Normalize disease codes", True)
        max_age = st.number_input("Remove ages above", 1, 150, 120)
        if st.button("Create cleaned dataset"):
            core.clean(ds, missing, normalize, int(max_age))
            st.rerun()
    with tabs[2]:
        if st.button("Run descriptive statistics"):
            core.record(ds, "analysis")
            st.dataframe(core.stats(df))
    with tabs[3]:
        options = (["trend"] if core.DATE_COL in df else []) + list(df.columns)
        column = st.selectbox("Chart", options)
        if st.button("Create chart"):
            png = core.chart(df, column)
            core.record(ds, "chart", column)
            st.image(png)
    with tabs[4]:
        fmt = st.selectbox("Format", ["pdf", "xlsx", "html"])
        st.caption("The report includes statistics and the charts you created for this dataset.")
        if st.button("Generate report"):
            st.session_state.report = (ds, fmt, core.export(ds, fmt))
        report = st.session_state.get("report")
        if report and report[:2] == (ds, fmt):
            st.download_button("Download report", report[2], f"health-care-{ds}.{fmt}")
    with tabs[5]:
        st.warning("This also removes derived datasets, charts, analyses and report records.")
        if st.checkbox(f"I want to remove dataset #{ds}", key=f"confirm{ds}") and st.button("Remove dataset"):
            core.delete(ds)
            st.session_state.pop("report", None)
            st.rerun()
except (LookupError, ValueError) as e:
    st.error(str(e))

history = core.artifacts()
if history:
    st.subheader("Analyses, charts and reports")
    st.dataframe(pd.DataFrame(history, columns=["ID", "Kind", "Detail", "Dataset"]), hide_index=True)
