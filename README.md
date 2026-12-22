# Health Care Analytics

A Streamlit app for descriptive analytics on pre-anonymized healthcare data.
It uses generated demo data by default. Never use public hosting with identifiable
or confidential patient data.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

## Deploy on Streamlit Community Cloud

1. Create a new app at [share.streamlit.io](https://share.streamlit.io).
2. Select this repository, the `main` branch, and `app.py` as the entry point.
3. Deploy, then immediately create your Data Analyst account before sharing the URL.

The first visitor can create the sole account. Streamlit Community Cloud storage is
temporary, so accounts and saved datasets may be lost on restart. The app uses
generated demo data unless a source database is configured; only use demo data on
public hosting.

## Configure a read-only data source

Set `SOURCE_URL`, `SOURCE_TABLE`, `SOURCE_DATE_COL`, and `SOURCE_CODE_COL` in the
deployment environment. Use a read-only database user. For MongoDB, dates must be
BSON dates. PostgreSQL and MySQL require their respective SQLAlchemy drivers in
`requirements.txt`.

## Tests

```bash
pytest
```
