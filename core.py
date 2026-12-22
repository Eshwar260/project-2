"""Storage, source extraction, cleansing, statistics and report export."""
import base64, hashlib, html, io, os, random, secrets, sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import matplotlib
matplotlib.use("Agg")
from matplotlib.figure import Figure
import pandas as pd
import sqlalchemy as sa

DB = os.getenv("APP_DB", "workspace.db")
DATE_COL = os.getenv("SOURCE_DATE_COL", "visit_date")
CODE_COL = os.getenv("SOURCE_CODE_COL", "disease_code")
SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY CHECK(id=1), name TEXT, salt BLOB, hash BLOB);
CREATE TABLE IF NOT EXISTS datasets(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT,
 parent_id INTEGER REFERENCES datasets(id) ON DELETE CASCADE, note TEXT, data TEXT, sha TEXT);
CREATE TABLE IF NOT EXISTS artifacts(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, spec TEXT,
 dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE);
CREATE TRIGGER IF NOT EXISTS immutable BEFORE UPDATE ON datasets
 BEGIN SELECT RAISE(ABORT,'datasets are read-only'); END;
"""

@contextmanager
def db():
    con = sqlite3.connect(DB)
    try:
        con.execute("PRAGMA foreign_keys=ON")
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()

def _hash(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)

def has_user():
    with db() as c:
        return c.execute("SELECT 1 FROM users").fetchone() is not None

def sign_up(name, password):
    if not name or len(password) < 8:
        raise ValueError("Enter a name and a password of at least 8 characters.")
    if has_user():
        raise ValueError("The Data Analyst account already exists.")
    salt = secrets.token_bytes(16)
    with db() as c:
        c.execute("INSERT INTO users VALUES(1,?,?,?)", (name, salt, _hash(password, salt)))

def log_in(name, password):
    with db() as c:
        row = c.execute("SELECT salt,hash FROM users WHERE name=?", (name,)).fetchone()
    return bool(row) and secrets.compare_digest(row[1], _hash(password, row[0]))

def _demo_url():
    path = "demo_source.db"
    if not os.path.exists(path):
        r = random.Random(7)
        rows = [{"visit_date": str(date(2025, 1, 1) + timedelta(r.randrange(720))),
                 "disease_code": r.choice(["E11.9", "e11.9 ", "I10", "J45.909"]),
                 "age": r.choice([None, 250] + list(range(18, 90))),
                 "length_of_stay": r.randrange(1, 15),
                 "outcome": r.choice(["Recovered", "Improved", "Readmitted", None])}
                for _ in range(600)]
        engine = sa.create_engine(f"sqlite:///{path}")
        pd.DataFrame(rows).to_sql("visits", engine, index=False, if_exists="replace")
        engine.dispose()
    return f"sqlite:///{path}"

def extract(start, end, codes):
    """Predefined filter: date range plus disease codes. Reads the source only."""
    if start > end:
        raise ValueError("Start date must be on or before end date.")
    url = os.getenv("SOURCE_URL") or _demo_url()
    table = os.getenv("SOURCE_TABLE", "visits")
    codes = [c.strip() for c in codes if c.strip()]
    stop = end + timedelta(1)
    if url.startswith("mongodb"):
        from pymongo import MongoClient
        query = {DATE_COL: {"$gte": datetime.combine(start, datetime.min.time()),
                            "$lt": datetime.combine(stop, datetime.min.time())}}
        if codes:
            query[CODE_COL] = {"$in": codes}
        with MongoClient(url) as client:
            return pd.DataFrame(client.get_default_database()[table].find(query, {"_id": 0}))
    engine = sa.create_engine(url)
    try:
        t = sa.Table(table, sa.MetaData(), autoload_with=engine)
        d = t.c[DATE_COL]
        lo, hi = (str(start), str(stop)) if isinstance(d.type, sa.String) else (start, stop)
        q = sa.select(t).where(d >= lo, d < hi)
        if codes:
            q = q.where(sa.func.upper(sa.func.trim(t.c[CODE_COL])).in_([c.upper() for c in codes]))
        with engine.connect() as con:
            return pd.read_sql(q, con)
    finally:
        engine.dispose()

def save(df, note, parent_id=None):
    if df.empty:
        raise ValueError("No rows to save. Widen the filters.")
    data = df.to_json(orient="table", index=False)
    with db() as c:
        try:
            return c.execute("INSERT INTO datasets(kind,parent_id,note,data,sha) VALUES(?,?,?,?,?)",
                ("derived" if parent_id else "source", parent_id, note, data,
                 hashlib.sha256(data.encode()).hexdigest()[:12])).lastrowid
        except sqlite3.IntegrityError:
            raise LookupError("The source dataset no longer exists.")

def datasets():
    with db() as c:
        return c.execute("SELECT id,kind,parent_id,note,sha FROM datasets ORDER BY id").fetchall()

def load(dataset_id):
    with db() as c:
        row = c.execute("SELECT data FROM datasets WHERE id=?", (dataset_id,)).fetchone()
    if not row:
        raise LookupError("That dataset no longer exists.")
    return pd.read_json(io.StringIO(row[0]), orient="table")

def delete(dataset_id):
    load(dataset_id)
    with db() as c:
        c.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))

def clean(dataset_id, missing="keep", normalize=True, max_age=120):
    df = load(dataset_id).copy()
    if normalize and CODE_COL in df:
        df[CODE_COL] = df[CODE_COL].astype("string").str.strip().str.upper()
    if "age" in df:  # anomaly filter; unknown ages are left for the missing-value step
        age = pd.to_numeric(df["age"], errors="coerce")
        df = df[age.isna() | age.between(0, max_age)].copy()
    if missing == "drop":
        df = df.dropna()
    elif missing == "fill":
        for col in df:
            known = df[col].dropna()
            if known.empty:
                continue
            if pd.api.types.is_numeric_dtype(df[col]):
                value = known.median()
                if pd.api.types.is_integer_dtype(df[col]):
                    value = int(round(value))
            else:
                value = known.mode().iloc[0]
            df[col] = df[col].fillna(value)
    return save(df, f"cleaned: missing={missing}, normalize={normalize}, max_age={max_age}", dataset_id)

def record(dataset_id, kind, spec=""):
    with db() as c:
        try:
            c.execute("INSERT INTO artifacts(kind,spec,dataset_id) VALUES(?,?,?)", (kind, spec, dataset_id))
        except sqlite3.IntegrityError:
            raise LookupError("That dataset no longer exists.")

def artifacts(dataset_id=None):
    with db() as c:
        rows = c.execute("SELECT id,kind,spec,dataset_id FROM artifacts ORDER BY id").fetchall()
    return [r for r in rows if dataset_id in (None, r[3])]

def stats(df):
    return df.describe(include="all").astype(object).fillna("").astype(str)

def chart(df, column):
    """column is a field name, or 'trend' for records per month."""
    fig = Figure(figsize=(7, 3.5))
    ax = fig.subplots()
    if column == "trend":
        months = pd.to_datetime(df[DATE_COL], errors="coerce").dropna().dt.strftime("%Y-%m")
        months.value_counts().sort_index().plot(ax=ax, marker="o")
        ax.set_title("Records per month")
    elif pd.api.types.is_numeric_dtype(df[column]):
        df[column].dropna().astype(float).plot.hist(ax=ax, title=column)
    else:
        df[column].value_counts().head(15).plot.bar(ax=ax, title=column)
    fig.tight_layout()
    out = io.BytesIO()
    fig.savefig(out, format="png", dpi=110)
    return out.getvalue()

def export(dataset_id, fmt):
    df = load(dataset_id)
    _, kind, parent, note, sha = next(r for r in datasets() if r[0] == dataset_id)
    ref = f"Dataset #{dataset_id} ({kind}, parent {parent or 'none'}), version {sha}"
    summary = stats(df)
    images = [chart(df, spec) for _, k, spec, _ in artifacts(dataset_id) if k == "chart"]
    out = io.BytesIO()
    if fmt == "html":
        pics = "".join(f'<p><img src="data:image/png;base64,{base64.b64encode(i).decode()}"></p>' for i in images)
        out.write(f"<meta charset='utf-8'><h1>Health Care report</h1><p>{html.escape(ref)}</p>"
                  f"{summary.to_html()}{pics}".encode())
    elif fmt == "xlsx":
        from openpyxl import Workbook
        from openpyxl.drawing.image import Image
        wb = Workbook()
        ws = wb.active
        ws.title = "Summary"
        ws.append([ref])
        ws.append(["statistic", *map(str, summary.columns)])
        for name, row in summary.iterrows():
            ws.append([name, *row])
        for row in ws.iter_rows():
            for cell in row:
                if cell.data_type == "f":  # never let data run as a formula
                    cell.data_type = "s"
        for n, img in enumerate(images):
            wb.create_sheet(f"Chart {n+1}").add_image(Image(io.BytesIO(img)), "A1")
        wb.save(out)
    elif fmt == "pdf":
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Image, Paragraph, SimpleDocTemplate
        style = getSampleStyleSheet()
        story = [Paragraph("Health Care report", style["Title"]), Paragraph(ref, style["Normal"])]
        for col in summary:
            text = "; ".join(f"{k}: {v}" for k, v in summary[col].items() if v != "")
            story.append(Paragraph(f"<b>{html.escape(str(col))}</b>: {html.escape(text)}", style["Normal"]))
        story += [Image(io.BytesIO(i), width=450, height=225) for i in images]
        SimpleDocTemplate(out).build(story)
    else:
        raise ValueError("Format must be pdf, xlsx or html.")
    record(dataset_id, "report", fmt)
    return out.getvalue()
