import streamlit as st
import sqlite3, re, io, os, json, secrets, hmac, hashlib, shutil
import extra_streamlit_components as stx
from datetime import datetime
from pathlib import Path
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
from plotly.subplots import make_subplots
import pdfplumber

# ── Config ────────────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Microgeração Solar",
    page_icon="☀️",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = Path("/data/microgeracao.db")
DB_PATH.parent.mkdir(exist_ok=True)

MASTER_KEY_ENV = "MICROGERACAO_MASTER_KEY"
REQUIRE_AUTH_ENV = "MICROGERACAO_REQUIRE_AUTH"
ADMIN_PASSWORD_ENV = "ADMIN_PASSWORD"
DAILY_PASSWORD_PREFIX = "vera"
AUTH_COOKIE_NAME = "mg_session"
SID_COOKIE = "mg_sid"
SESSION_DIR = DB_PATH.parent / "sessions"
MAX_COOKIE_POLLS = 8
EXPORT_VERSION = 1

CONSUMO_EXPORT_COLS = [
    "periodo", "ano", "mes", "cliente", "codigo",
    "consumido", "injetado", "faturado", "compensado", "credito",
]
GERACAO_EXPORT_COLS = [
    "periodo", "ano", "mes", "injetado_mes", "injetado_acum", "saldo_ant",
]

CLIENTS = {
    "7046869235": "Vera",
    "7046933162": "Paulinho",
    "7052902252": "André",
    "7052902090": "Marize",
}

CLIENT_COLORS = {
    "Vera":     "#1D9E75",
    "Paulinho": "#7F77DD",
    "André":    "#D85A30",
    "Marize":   "#378ADD",
}

MONTH_ORDER = {
    "jan":1,"fev":2,"mar":3,"abr":4,"mai":5,"jun":6,
    "jul":7,"ago":8,"set":9,"out":10,"nov":11,"dez":12
}
MES_NUM_TO_ABREV = {num: abr for abr, num in MONTH_ORDER.items()}

PLANT_NAME = "Veronica Barbosa Ximenes da Luz"
UTILITY_NAME = "Neoenergia Pernambuco"

PLOTLY_PRINT_CONFIG = {"displayModeBar": False, "responsive": True}

def fmt_kwh_br(value):
    """Inteiro em kWh com separador de milhar pt-BR (ex.: 39028 → 39.028)."""
    return f"{int(value):,}".replace(",", ".") + " kWh"

DASHBOARD_PRINT_CSS = """
<style>
  .report-doc { margin-bottom: 0.5rem; }
  .report-title {
    font-size: 1.65rem; font-weight: 700; color: #0F6E56; margin: 0 0 0.2rem 0;
  }
  .report-subtitle { font-size: 1rem; color: #444; margin: 0 0 0.5rem 0; }
  .report-meta {
    font-size: 0.88rem; color: #666; padding-bottom: 0.85rem;
    margin-bottom: 1rem; border-bottom: 2px solid #1D9E75;
  }
  .report-section-title {
    font-size: 1.1rem; font-weight: 600; color: #0F6E56;
    border-left: 4px solid #1D9E75; padding-left: 0.65rem;
    margin: 0 0 0.75rem 0;
  }
  .report-subsection-title {
    font-size: 0.95rem; font-weight: 600; color: #333; margin: 1rem 0 0.5rem 0;
  }
  .print-hint {
    background: #f0faf6; border: 1px solid #9FE1CB; border-radius: 6px;
    padding: 0.65rem 0.85rem; font-size: 0.88rem; margin-bottom: 1rem;
  }
  .print-hint kbd {
    background: #fff; border: 1px solid #ccc; border-radius: 3px;
    padding: 0.1rem 0.35rem; font-size: 0.82rem;
  }
  .print-only { display: none; }
  .report-block { margin-bottom: 1.25rem; }
  div[data-testid="stMetric"] {
    background: #fafafa; border: 1px solid #e8e8e8;
    border-radius: 6px; padding: 0.5rem 0.75rem;
  }
  @media print {
    @page { size: A4 portrait; margin: 14mm; }
    header[data-testid="stHeader"],
    [data-testid="stSidebar"],
    [data-testid="stToolbar"],
    [data-testid="stSelectbox"],
    footer, .screen-only { display: none !important; }
    .print-only { display: block !important; }
    .main .block-container {
      max-width: 100% !important; padding-top: 0 !important; padding-left: 0 !important;
      padding-right: 0 !important;
    }
    [data-testid="stAppViewContainer"] { margin-left: 0 !important; }
    [data-testid="stVerticalBlock"] > div[data-testid="stHorizontalBlock"] {
      flex-direction: column !important;
    }
    [data-testid="column"] {
      width: 100% !important; min-width: 100% !important; flex: 1 1 100% !important;
    }
    .report-section, .report-block {
      page-break-inside: avoid; break-inside: avoid;
    }
    .page-break-before {
      page-break-before: always; break-before: page;
    }
    div[data-testid="stMetric"] { break-inside: avoid; }
    .js-plotly-plot { page-break-inside: avoid; }
  }
</style>
"""

# ── DB ────────────────────────────────────────────────────────────────────────
def get_conn():
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS consumo (
            id        INTEGER PRIMARY KEY AUTOINCREMENT,
            periodo   TEXT NOT NULL,
            ano       INTEGER NOT NULL,
            mes       INTEGER NOT NULL,
            cliente   TEXT NOT NULL,
            codigo    TEXT NOT NULL,
            consumido INTEGER,
            injetado  INTEGER,
            faturado  INTEGER,
            compensado INTEGER,
            credito   INTEGER,
            UNIQUE(periodo, codigo)
        );
        CREATE TABLE IF NOT EXISTS geracao (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            periodo       TEXT NOT NULL UNIQUE,
            ano           INTEGER NOT NULL,
            mes           INTEGER NOT NULL,
            injetado_mes  INTEGER,
            injetado_acum INTEGER,
            saldo_ant     INTEGER
        );
        CREATE TABLE IF NOT EXISTS uploads (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            filename   TEXT,
            periodo    TEXT,
            uploaded_at TEXT DEFAULT (datetime('now','localtime'))
        );
    """)
    conn.commit()
    conn.close()

# ── Auth ──────────────────────────────────────────────────────────────────────
def auth_is_required():
    """true/1/yes/on exige senha; false/0/no/off deixa o app aberto."""
    val = os.environ.get(REQUIRE_AUTH_ENV, "false").strip().lower()
    return val in ("1", "true", "yes", "on")

def admin_password_configured():
    return bool(os.environ.get(ADMIN_PASSWORD_ENV, "").strip())

def verify_admin_password(candidate):
    expected = os.environ.get(ADMIN_PASSWORD_ENV, "").strip()
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate.strip(), expected)

def master_key_from_env():
    return os.environ.get(MASTER_KEY_ENV, "").strip()

def daily_password():
    """Senha do dia: vera + DDMMAA (ex.: 25/05/2026 → vera250526)."""
    return f"{DAILY_PASSWORD_PREFIX}{datetime.now().strftime('%d%m%y')}"

def get_master_key():
    env_key = master_key_from_env()
    if env_key:
        return env_key
    return daily_password()

def verify_master_key(candidate):
    expected = get_master_key()
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate.strip().lower(), expected.lower())

def master_key_source_label():
    if master_key_from_env():
        return f"override fixo ({MASTER_KEY_ENV})"
    return "senha do dia (vera + DDMMAA)"

COOKIE_MGR_WIDGET_KEY = "mg_cookies_widget"

def cookie_manager():
    if "_cookie_mgr_obj" not in st.session_state:
        st.session_state._cookie_mgr_obj = stx.CookieManager(key=COOKIE_MGR_WIDGET_KEY)
    return st.session_state._cookie_mgr_obj

def end_of_today():
    now = datetime.now()
    return now.replace(hour=23, minute=59, second=59, microsecond=0)

def make_auth_token():
    key = get_master_key()
    day = datetime.now().strftime("%Y-%m-%d")
    msg = f"{day}:{hashlib.sha256(key.encode()).hexdigest()[:12]}"
    sig = hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{msg}:{sig}"

def verify_auth_token(token):
    try:
        msg, sig = token.rsplit(":", 1)
    except (ValueError, AttributeError):
        return False
    key = get_master_key()
    if not key:
        return False
    expected_sig = hmac.new(key.encode(), msg.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected_sig):
        return False
    day = msg.split(":")[0]
    return day == datetime.now().strftime("%Y-%m-%d")

def _session_path(sid):
    return SESSION_DIR / sid

def prune_sessions():
    if SESSION_DIR.exists():
        for path in SESSION_DIR.iterdir():
            if path.is_file():
                path.unlink()

def create_persistent_session():
    """Grava sessão no servidor e no navegador (sobrevive ao F5)."""
    prune_sessions()
    SESSION_DIR.mkdir(exist_ok=True)
    sid = secrets.token_urlsafe(24)
    token = make_auth_token()
    _session_path(sid).write_text(token, encoding="utf-8")
    secs = max(int((end_of_today() - datetime.now()).total_seconds()), 300)
    cm = cookie_manager()
    cm.set(SID_COOKIE, sid, max_age=secs, same_site="lax", key="mg_set_sid")
    cm.set(AUTH_COOKIE_NAME, token, max_age=secs, same_site="lax", key="mg_set_auth")

def clear_auth_cookie():
    cm = cookie_manager()
    cookies = cm.get_all() or {}
    sid = cookies.get(SID_COOKIE)
    if sid:
        _session_path(sid).unlink(missing_ok=True)
    if cookies.get(AUTH_COOKIE_NAME):
        cm.delete(AUTH_COOKIE_NAME, key="mg_del_auth")
    if sid:
        cm.delete(SID_COOKIE, key="mg_del_sid")

def try_restore_auth_from_cookie():
    cookies = cookie_manager().get_all()
    if cookies is None or not isinstance(cookies, dict):
        return None

    sid = cookies.get(SID_COOKIE)
    if sid:
        path = _session_path(sid)
        if path.exists():
            token = path.read_text(encoding="utf-8").strip()
            if verify_auth_token(token):
                st.session_state.authenticated = True
                return True
            path.unlink(missing_ok=True)

    token = cookies.get(AUTH_COOKIE_NAME)
    if token and verify_auth_token(token):
        st.session_state.authenticated = True
        return True
    if token:
        clear_auth_cookie()
    return False

def logout():
    st.session_state.pop("authenticated", None)
    st.session_state.pop("_cookie_polls", None)
    prune_sessions()
    clear_auth_cookie()

def render_login():
    st.title("Microgeração Solar")
    st.caption("Acesso restrito")

    key_input = st.text_input("Senha", type="password", autocomplete="current-password")
    if st.button("Entrar", type="primary", use_container_width=True):
        if verify_master_key(key_input):
            st.session_state.authenticated = True
            create_persistent_session()
            st.session_state._cookie_polls = 0
            st.rerun()
        st.error("Senha inválida.")
    st.stop()

def require_auth():
    init_db()
    if not auth_is_required():
        return

    if st.session_state.get("authenticated"):
        return

    restored = try_restore_auth_from_cookie()
    if restored is None:
        polls = st.session_state.get("_cookie_polls", 0)
        if polls < MAX_COOKIE_POLLS:
            st.session_state._cookie_polls = polls + 1
            st.rerun()
    elif restored:
        st.session_state._cookie_polls = 0
        return

    st.session_state._cookie_polls = 0
    render_login()

# ── Export / Import ───────────────────────────────────────────────────────────
def _rows_to_dicts(cursor, table, columns=None):
    if columns:
        return [dict(zip(columns, row)) for row in cursor.fetchall()]
    return [dict(row) for row in cursor.fetchall()]

def export_json_payload():
    conn = get_conn()
    consumo = _rows_to_dicts(
        conn.execute(
            f"SELECT {', '.join(CONSUMO_EXPORT_COLS)} FROM consumo ORDER BY ano, mes, cliente"
        ),
        "consumo",
        CONSUMO_EXPORT_COLS,
    )
    geracao = _rows_to_dicts(
        conn.execute(
            f"SELECT {', '.join(GERACAO_EXPORT_COLS)} FROM geracao ORDER BY ano, mes"
        ),
        "geracao",
        GERACAO_EXPORT_COLS,
    )
    uploads = [dict(r) for r in conn.execute(
        "SELECT filename, periodo, uploaded_at FROM uploads ORDER BY uploaded_at"
    ).fetchall()]
    conn.close()
    return {
        "version": EXPORT_VERSION,
        "exported_at": datetime.now().isoformat(timespec="seconds"),
        "consumo": consumo,
        "geracao": geracao,
        "uploads": uploads,
    }

def export_json_bytes():
    return json.dumps(export_json_payload(), ensure_ascii=False, indent=2).encode("utf-8")

def _import_consumo_row(conn, row):
    conn.execute(
        f"""
        INSERT OR IGNORE INTO consumo
        ({', '.join(CONSUMO_EXPORT_COLS)})
        VALUES ({', '.join('?' * len(CONSUMO_EXPORT_COLS))})
        """,
        tuple(row[c] for c in CONSUMO_EXPORT_COLS),
    )
    return conn.execute("SELECT changes()").fetchone()[0]

def _import_geracao_row(conn, row):
    conn.execute(
        f"""
        INSERT OR IGNORE INTO geracao
        ({', '.join(GERACAO_EXPORT_COLS)})
        VALUES ({', '.join('?' * len(GERACAO_EXPORT_COLS))})
        """,
        tuple(row[c] for c in GERACAO_EXPORT_COLS),
    )
    return conn.execute("SELECT changes()").fetchone()[0]

def import_json_payload(payload, replace=False):
    if payload.get("version") != EXPORT_VERSION:
        raise ValueError(
            f"Versão do arquivo não suportada (esperado {EXPORT_VERSION})."
        )
    for table in ("consumo", "geracao", "uploads"):
        if table not in payload:
            raise ValueError(f"Arquivo inválido: falta a tabela '{table}'.")

    conn = get_conn()
    inserted_c = inserted_g = inserted_u = skipped = 0

    if replace:
        conn.executescript("DELETE FROM consumo; DELETE FROM geracao; DELETE FROM uploads;")

    for row in payload["consumo"]:
        if not all(k in row for k in CONSUMO_EXPORT_COLS):
            raise ValueError("Linha de consumo com campos incompletos.")
        if _import_consumo_row(conn, row):
            inserted_c += 1
        else:
            skipped += 1

    for row in payload["geracao"]:
        if not all(k in row for k in GERACAO_EXPORT_COLS):
            raise ValueError("Linha de geração com campos incompletos.")
        if _import_geracao_row(conn, row):
            inserted_g += 1
        else:
            skipped += 1

    for row in payload["uploads"]:
        conn.execute(
            "INSERT INTO uploads (filename, periodo, uploaded_at) VALUES (?, ?, ?)",
            (row.get("filename"), row.get("periodo"), row.get("uploaded_at")),
        )
        inserted_u += 1

    conn.commit()
    conn.close()
    return inserted_c, inserted_g, inserted_u, skipped

def import_db_bytes(data):
    if not data.startswith(b"SQLite format 3"):
        raise ValueError("Arquivo não é um banco SQLite válido.")
    backup = DB_PATH.with_suffix(".db.bak")
    if DB_PATH.exists():
        shutil.copy2(DB_PATH, backup)
    temp = DB_PATH.with_suffix(".db.tmp")
    temp.write_bytes(data)
    temp.replace(DB_PATH)

# ── Parser ────────────────────────────────────────────────────────────────────
def parse_periodo(text):
    """Extrai 'mm/yyyy' do texto do período."""
    meses = {"janeiro":"01","fevereiro":"02","março":"03","marco":"03","abril":"04",
              "maio":"05","junho":"06","julho":"07","agosto":"08","setembro":"09",
              "outubro":"10","novembro":"11","dezembro":"12"}
    m = re.search(r'Per[ií]odo[:\s]+(\w+)\s+de\s+(\d{4})', text, re.IGNORECASE)
    if m:
        mes_nome = m.group(1).lower().strip()
        ano = m.group(2)
        mes_num = meses.get(mes_nome, "00")
        return f"{mes_num}/{ano}", int(ano), int(mes_num)
    return None, None, None

def periodo_abrev(ano, mes):
    abr = MES_NUM_TO_ABREV.get(mes)
    return f"{abr}/{ano}" if abr else f"{mes:02d}/{ano}"

def aplicar_saldo_credito_consumo(consumo_rows, ano, mes, saldos_credito):
    """Aplica saldo acumulado do resumo às linhas do período do relatório."""
    if not saldos_credito:
        return
    for row in consumo_rows:
        if row["ano"] == ano and row["mes"] == mes:
            saldo = saldos_credito.get(row["codigo"])
            if saldo is not None:
                row["credito"] = saldo

def parse_saldo_credito_resumo(text):
    """Extrai saldo acumulado por unidade da seção RESUMO DO SALDO DE CRÉDITO POR UNIDADE."""
    header = re.search(
        r"RESUMO\s+DO\s+SALDO\s+DE\s+CR[EÉ]DITO\s+POR\s+UNIDADE",
        text,
        re.IGNORECASE,
    )
    if not header:
        return {}
    chunk = text[header.end() : header.end() + 1200]
    saldos = {}
    for m in re.finditer(r"(70\d{8})\s+(\d+)\s+(\d+)", chunk):
        codigo, saldo = m.group(1), int(m.group(3))
        if codigo not in CLIENTS:
            continue
        saldos[codigo] = saldo
    return saldos

def parse_pdf(uploaded_file):
    """Extrai dados de consumo e geração de um PDF da Neoenergia."""
    results = {"consumo": [], "geracao": None, "periodo": None, "errors": []}

    try:
        with pdfplumber.open(io.BytesIO(uploaded_file.read())) as pdf:
            full_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    except Exception as e:
        results["errors"].append(f"Erro ao ler PDF: {e}")
        return results

    periodo_str, ano, mes = parse_periodo(full_text)
    if not periodo_str:
        results["errors"].append("Não foi possível identificar o período do relatório.")
        return results
    results["periodo"] = periodo_str
    saldos_credito = parse_saldo_credito_resumo(full_text)

    # Geração — linha do tipo:  Gerador 3203793838 3616767 NNNNN NNNNN MM/YYYY NNN NNN NNNNN
    gen_match = re.search(
        r'Gerador\s+\d+\s+\d+\s+\d+\s+\d+\s+\d{2}/\d{4}\s+(\d+)\s+(\d+)\s+(\d+)',
        full_text)
    if gen_match:
        results["geracao"] = {
            "periodo": periodo_str, "ano": ano, "mes": mes,
            "injetado_mes":  int(gen_match.group(1)),
            "saldo_ant":     int(gen_match.group(2)),
            "injetado_acum": int(gen_match.group(3)),
        }

    # Consumo — tabela "DADOS DOS ÚLTIMOS 13 MESES"
    # Formato: mm/yyyy  codigo  consumido  [injetado]  faturado  compensado  [credito]
    pattern = re.compile(
        r'(\w{3}/\d{4})\s+(70\d{8})\s+(\d+)\s+(\d+)?\s*(\d+)\s+(\d+)\s*(\d+)?'
    )
    seen = set()
    for m_obj in pattern.finditer(full_text):
        periodo_row = m_obj.group(1)
        codigo      = m_obj.group(2)
        consumido   = int(m_obj.group(3))
        g4          = m_obj.group(4)
        g5          = int(m_obj.group(5))
        g6          = int(m_obj.group(6))
        g7          = m_obj.group(7)

        # Heurística: se grupo 4 presente e >500 provavelmente é injetado (gerador)
        if g4 and int(g4) > 200:
            injetado, faturado, compensado = int(g4), g5, g6
        else:
            injetado, faturado, compensado = None, g5, g6

        credito = int(g7) if g7 else 0

        key = (periodo_row, codigo)
        if key in seen:
            continue
        seen.add(key)

        mes_abr, ano_row = periodo_row.split("/")
        mes_num = MONTH_ORDER.get(mes_abr[:3].lower(), 0)
        nome_cliente = CLIENTS.get(codigo, codigo)

        results["consumo"].append({
            "periodo":   periodo_row,
            "ano":       int(ano_row),
            "mes":       mes_num,
            "cliente":   nome_cliente,
            "codigo":    codigo,
            "consumido": consumido,
            "injetado":  injetado,
            "faturado":  faturado,
            "compensado":compensado,
            "credito":   credito,
        })

    aplicar_saldo_credito_consumo(results["consumo"], ano, mes, saldos_credito)

    if not results["consumo"]:
        results["errors"].append("Nenhuma linha de consumo encontrada. Verifique o formato do PDF.")
    if saldos_credito:
        results["saldo_credito_resumo"] = saldos_credito
    else:
        results["errors"].append(
            "Aviso: seção 'Resumo do saldo de crédito por unidade' não encontrada no PDF. "
            "Crédito acumulado ficará zerado."
        )

    return results

def save_to_db(parsed, ignore_duplicates=False, filename=None):
    conn = get_conn()
    inserted_c = 0
    inserted_g = 0
    skipped = 0

    if ignore_duplicates:
        consumo_sql = """
            INSERT OR IGNORE INTO consumo
            (periodo, ano, mes, cliente, codigo, consumido, injetado, faturado, compensado, credito)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """
    else:
        consumo_sql = """
            INSERT INTO consumo
            (periodo, ano, mes, cliente, codigo, consumido, injetado, faturado, compensado, credito)
            VALUES (?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(periodo, codigo) DO UPDATE SET
                ano=excluded.ano, mes=excluded.mes, cliente=excluded.cliente,
                consumido=excluded.consumido, injetado=excluded.injetado,
                faturado=excluded.faturado, compensado=excluded.compensado,
                credito=excluded.credito
        """

    for row in parsed["consumo"]:
        try:
            conn.execute(consumo_sql, (
                row["periodo"], row["ano"], row["mes"], row["cliente"], row["codigo"],
                row["consumido"], row["injetado"], row["faturado"],
                row["compensado"], row["credito"],
            ))
            if conn.execute("SELECT changes()").fetchone()[0]:
                inserted_c += 1
            else:
                skipped += 1
        except Exception:
            skipped += 1

    if parsed["geracao"]:
        g = parsed["geracao"]
        try:
            conn.execute("""
                INSERT OR IGNORE INTO geracao (periodo, ano, mes, injetado_mes, injetado_acum, saldo_ant)
                VALUES (?,?,?,?,?,?)
            """, (g["periodo"], g["ano"], g["mes"], g["injetado_mes"], g["injetado_acum"], g["saldo_ant"]))
            if conn.execute("SELECT changes()").fetchone()[0]:
                inserted_g = 1
            else:
                skipped += 1
        except Exception:
            skipped += 1

    if filename and parsed.get("periodo"):
        conn.execute(
            "INSERT INTO uploads (filename, periodo) VALUES (?, ?)",
            (filename, parsed["periodo"]),
        )

    conn.commit()
    conn.close()
    return inserted_c, inserted_g, skipped

def clear_all_data():
    conn = get_conn()
    conn.executescript("DELETE FROM consumo; DELETE FROM geracao; DELETE FROM uploads;")
    conn.commit()
    conn.close()
    st.cache_data.clear()
    for key in ("upload_sig", "upload_summary", "confirm_clear_upload"):
        st.session_state.pop(key, None)

def process_upload_batch(files):
    summary = []
    for f in files:
        row = {"Arquivo": f.name, "Período": "—", "Status": "erro", "Consumo": 0, "Geração": 0}
        parsed = parse_pdf(f)
        fatal = [
            e for e in parsed["errors"]
            if "Nenhuma linha" in e or "identificar o período" in e
        ]
        if fatal or not parsed.get("periodo") or not parsed["consumo"]:
            row["Status"] = "; ".join(parsed["errors"]) if parsed["errors"] else "período não identificado"
            summary.append(row)
            continue

        ic, ig, sk = save_to_db(parsed, ignore_duplicates=True, filename=f.name)
        row["Período"] = parsed["periodo"]
        row["Consumo"] = ic
        row["Geração"] = ig
        if ic == 0 and ig == 0:
            row["Status"] = "duplicado — ignorado"
        else:
            row["Status"] = "importado"
            if sk:
                row["Status"] += f" ({sk} duplicata(s))"
        summary.append(row)
    return summary

# ── Load data ─────────────────────────────────────────────────────────────────
@st.cache_data(ttl=5)
def load_consumo():
    conn = get_conn()
    df = pd.read_sql("SELECT * FROM consumo ORDER BY ano, mes, cliente", conn)
    conn.close()
    if df.empty:
        return df
    df["periodo_dt"] = pd.to_datetime(df["ano"].astype(str) + "-" + df["mes"].astype(str).str.zfill(2) + "-01")
    return df

@st.cache_data(ttl=5)
def load_geracao():
    conn = get_conn()
    df = pd.read_sql("SELECT * FROM geracao ORDER BY ano, mes", conn)
    conn.close()
    if df.empty:
        return df
    df["periodo_dt"] = pd.to_datetime(df["ano"].astype(str) + "-" + df["mes"].astype(str).str.zfill(2) + "-01")
    return df

# ── Charts ────────────────────────────────────────────────────────────────────
def chart_consumo_historico(df):
    fig = go.Figure()
    for cliente, color in CLIENT_COLORS.items():
        sub = df[df["cliente"] == cliente].sort_values("periodo_dt")
        if sub.empty:
            continue
        fig.add_trace(go.Scatter(
            x=sub["periodo_dt"], y=sub["consumido"],
            name=cliente, line=dict(color=color, width=2),
            mode="lines+markers", marker=dict(size=4),
            hovertemplate=f"<b>{cliente}</b><br>%{{x|%b/%Y}}: %{{y}} kWh<extra></extra>"
        ))
    fig.update_layout(
        title="Consumo mensal por cliente (kWh da rede)",
        xaxis_title=None, yaxis_title="kWh",
        legend=dict(orientation="h", y=-0.15),
        hovermode="x unified",
        plot_bgcolor="white", paper_bgcolor="white",
        margin=dict(t=40, b=40, l=50, r=20),
        height=360,
        xaxis=dict(showgrid=False, tickformat="%b/%y"),
        yaxis=dict(gridcolor="#EEEEEE"),
    )
    return fig

def chart_geracao(dg):
    dg = dg.sort_values("periodo_dt")
    fig = make_subplots(specs=[[{"secondary_y": True}]])
    fig.add_trace(go.Bar(
        x=dg["periodo_dt"], y=dg["injetado_mes"],
        name="Injetado no mês", marker_color="rgba(29, 158, 117, 0.5)",
        hovertemplate="%{x|%b/%Y}: %{y} kWh<extra></extra>"
    ), secondary_y=False)
    if len(dg) >= 2:
        x_idx = np.arange(len(dg))
        slope, intercept = np.polyfit(x_idx, dg["injetado_mes"].values, 1)
        tendencia = intercept + slope * x_idx
        if slope < -1:
            tendencia_txt = f"queda ({slope:+.0f} kWh/mês)"
        elif slope > 1:
            tendencia_txt = f"alta ({slope:+.0f} kWh/mês)"
        else:
            tendencia_txt = f"estável ({slope:+.0f} kWh/mês)"
        fig.add_trace(go.Scatter(
            x=dg["periodo_dt"], y=tendencia,
            name=f"Tendência — {tendencia_txt}",
            mode="lines",
            line=dict(color="#D85A30", width=2, dash="dash"),
            hovertemplate="Tendência: %{y:.0f} kWh<extra></extra>",
        ), secondary_y=False)
    fig.add_trace(go.Scatter(
        x=dg["periodo_dt"], y=dg["injetado_acum"],
        name="Acumulado total", line=dict(color="#0F6E56", width=2, dash="dot"),
        mode="lines", hovertemplate="Acum: %{y} kWh<extra></extra>"
    ), secondary_y=True)
    fig.update_layout(
        title="Energia injetada pela planta geradora",
        plot_bgcolor="white", paper_bgcolor="white",
        legend=dict(orientation="h", y=-0.15),
        margin=dict(t=40, b=40, l=50, r=50),
        height=340,
        xaxis=dict(showgrid=False, tickformat="%b/%y"),
        yaxis=dict(gridcolor="#EEEEEE", title="kWh/mês"),
    )
    fig.update_yaxes(title_text="Acumulado (kWh)", secondary_y=True)
    return fig

def chart_sazonalidade(dg):
    meses_abrev = ["jan","fev","mar","abr","mai","jun","jul","ago","set","out","nov","dez"]
    por_mes = dg.groupby("mes")["injetado_mes"].mean().reset_index()
    por_mes = por_mes.sort_values("mes")
    por_mes["mes_nome"] = por_mes["mes"].apply(lambda x: meses_abrev[x-1] if 1<=x<=12 else str(x))
    media = por_mes["injetado_mes"].mean()
    colors_bar = ["#1D9E75" if v >= media else "#9FE1CB" for v in por_mes["injetado_mes"]]
    fig = go.Figure(go.Bar(
        x=por_mes["mes_nome"], y=por_mes["injetado_mes"].round(),
        marker_color=colors_bar,
        text=por_mes["injetado_mes"].round().astype(int),
        textposition="outside",
        hovertemplate="%{x}: %{y:.0f} kWh<extra></extra>"
    ))
    fig.add_hline(y=media, line_dash="dot", line_color="#D85A30",
                  annotation_text=f"Média: {media:.0f} kWh", annotation_position="top right")
    fig.update_layout(
        title="Sazonalidade — média de injeção por mês do ano",
        plot_bgcolor="white", paper_bgcolor="white",
        yaxis=dict(gridcolor="#EEEEEE", title="kWh (média)"),
        xaxis=dict(showgrid=False),
        margin=dict(t=40, b=30, l=50, r=20),
        height=300,
    )
    return fig

def chart_anual(dg):
    anual = dg.groupby("ano").agg(total=("injetado_mes","sum"), meses=("injetado_mes","count")).reset_index()
    anual["media"] = (anual["total"] / anual["meses"]).round()
    fig = make_subplots(rows=1, cols=2,
        subplot_titles=("Total injetado por ano (kWh)", "Média mensal por ano (kWh)"))
    palette = ["#1D9E75","#0F6E56","#5DCAA5","#9FE1CB"]
    fig.add_trace(go.Bar(x=anual["ano"].astype(str), y=anual["total"],
        marker_color=palette[:len(anual)], text=anual["total"], textposition="outside",
        hovertemplate="%{x}: %{y:,} kWh<extra></extra>", showlegend=False), row=1, col=1)
    fig.add_trace(go.Bar(x=anual["ano"].astype(str), y=anual["media"],
        marker_color=palette[:len(anual)], text=anual["media"], textposition="outside",
        hovertemplate="%{x}: %{y} kWh/mês<extra></extra>", showlegend=False), row=1, col=2)
    fig.update_layout(
        plot_bgcolor="white", paper_bgcolor="white",
        height=320, margin=dict(t=50, b=30, l=40, r=20))
    fig.update_yaxes(gridcolor="#EEEEEE")
    fig.update_xaxes(showgrid=False)
    return fig

def periodos_ordenados(df):
    return (
        df[["periodo", "ano", "mes"]]
        .drop_duplicates()
        .sort_values(["ano", "mes"])
        ["periodo"]
        .tolist()
    )

def chart_consumo_ranking(df_periodo):
    df_rank = df_periodo.sort_values("consumido", ascending=True)
    colors = [CLIENT_COLORS.get(c, "#888888") for c in df_rank["cliente"]]
    fig = go.Figure(go.Bar(
        x=df_rank["consumido"],
        y=df_rank["cliente"],
        orientation="h",
        marker_color=colors,
        text=df_rank["consumido"].astype(int),
        textposition="outside",
        hovertemplate="%{y}: %{x} kWh<extra></extra>",
    ))
    fig.update_layout(
        title="Ranking de consumo",
        plot_bgcolor="white",
        paper_bgcolor="white",
        xaxis=dict(gridcolor="#EEEEEE", title="kWh"),
        yaxis=dict(showgrid=False),
        margin=dict(t=40, b=30, l=80, r=40),
        height=max(220, 56 * len(df_rank)),
    )
    return fig

def credito_acumulado_por_cliente(dc):
    """Saldo de crédito acumulado por cliente (último período com valor no banco)."""
    ultimo = dc.sort_values("periodo_dt").groupby("cliente").tail(1)
    return ultimo.set_index("cliente")["credito"]

def tabela_consumo_pivot(dc):
    """Períodos nas linhas, clientes nas colunas (scroll vertical)."""
    periodos = [p for p in periodos_ordenados(dc) if p in dc["periodo"].unique()]
    clientes = sorted(dc["cliente"].unique())
    pivot = dc.pivot_table(
        index="periodo", columns="cliente", values="consumido", aggfunc="sum"
    ).reindex(index=periodos, columns=clientes)
    pivot = pivot.fillna(0)
    pivot.index.name = "Período"
    credito = credito_acumulado_por_cliente(dc).reindex(clientes).fillna(0)
    pivot.loc["Crédito acum."] = credito.values
    return pivot.astype("Int64")

def inject_dashboard_print_css():
    st.markdown(DASHBOARD_PRINT_CSS, unsafe_allow_html=True)

def render_print_hint():
    st.markdown(
        '<div class="screen-only print-hint">'
        "<strong>Salvar como PDF:</strong> use <kbd>Ctrl+P</kbd> (Windows/Linux) "
        "ou <kbd>Cmd+P</kbd> (Mac), destino <em>Salvar como PDF</em>. "
        "Ative <em>Gráficos de fundo</em> se algum gráfico sair em branco. "
        "Desmarque cabeçalho e rodapé do navegador."
        "</div>",
        unsafe_allow_html=True,
    )

def render_report_header(dc, dg):
    if not dc.empty:
        periodo_txt = f"{dc['periodo'].min()} a {dc['periodo'].max()}"
        clientes_txt = ", ".join(sorted(dc["cliente"].unique()))
    elif not dg.empty:
        periodo_txt = f"{dg['periodo'].min()} a {dg['periodo'].max()}"
        clientes_txt = "—"
    else:
        periodo_txt = clientes_txt = "—"
    emitido = datetime.now().strftime("%d/%m/%Y às %H:%M")
    st.markdown(
        f'<div class="report-doc">'
        f'<div class="report-title">Relatório de Microgeração Solar</div>'
        f'<div class="report-subtitle">{PLANT_NAME} · {UTILITY_NAME}</div>'
        f'<div class="report-meta">'
        f"<b>Período dos dados:</b> {periodo_txt} &nbsp;·&nbsp; "
        f"<b>Clientes:</b> {clientes_txt} &nbsp;·&nbsp; "
        f"<b>Emitido em:</b> {emitido}"
        f"</div></div>",
        unsafe_allow_html=True,
    )

def section_heading(text):
    st.markdown(f'<p class="report-section-title">{text}</p>', unsafe_allow_html=True)

def plotly_chart_print(fig, key=None):
    kwargs = {"use_container_width": True, "config": PLOTLY_PRINT_CONFIG}
    if key:
        kwargs["key"] = key
    st.plotly_chart(fig, **kwargs)

def render_kpis_resumo(dc, dg):
    items = []
    if not dg.empty:
        dg = dg.sort_values("periodo_dt")
        latest = dg.loc[dg["periodo_dt"].idxmax()]
        ref = periodo_abrev(int(latest["ano"]), int(latest["mes"]))
        items.extend([
            (
                f"Geração total (último mês — {ref})",
                fmt_kwh_br(latest["injetado_mes"]),
                f"Energia injetada pela usina no período {ref} (linha Gerador do PDF).",
            ),
            ("Total injetado (soma dos meses)", fmt_kwh_br(dg["injetado_mes"].sum()), None),
            (
                f"Saldo acumulado — usina ({ref})",
                fmt_kwh_br(latest["injetado_acum"]),
                "Total histórico injetado na **usina** (linha Gerador no PDF). "
                "Não é a soma dos saldos por conta de consumo.",
            ),
            ("Média mensal (geração)", fmt_kwh_br(dg["injetado_mes"].mean()), None),
        ])
    if not dc.empty:
        last = dc[dc["periodo_dt"] == dc["periodo_dt"].max()]
        credito_por_conta = credito_acumulado_por_cliente(dc)
        ref_cred = periodos_ordenados(dc)[-1]
        n_contas = len(credito_por_conta)
        items.extend([
            ("Consumo total (último mês)", fmt_kwh_br(last["consumido"].sum()), None),
            (
                f"Saldo acumulado — contas ({ref_cred})",
                fmt_kwh_br(credito_por_conta.sum()),
                f"Soma do saldo de crédito de {n_contas} UCs na seção "
                "*Resumo do saldo de crédito por unidade* ({ref_cred}). "
                "É o crédito **restante** em cada conta, não o total injetado na usina.",
            ),
            ("Meses registrados", str(dc["periodo"].nunique()), None),
        ])
    if not items:
        return
    per_row = 4
    for i in range(0, len(items), per_row):
        chunk = items[i : i + per_row]
        cols = st.columns(len(chunk))
        for col, item in zip(cols, chunk):
            label, value, help_txt = item
            col.metric(label, value, help=help_txt)

def render_consumo_ranking_tabela(dc):
    periodos = periodos_ordenados(dc)
    if not periodos:
        return

    opcoes = ["Último mês"] + list(reversed(periodos))
    periodo_sel = st.selectbox("Período do ranking", opcoes)

    periodo_rank = periodos[-1] if periodo_sel == "Último mês" else periodo_sel
    df_periodo = dc[dc["periodo"] == periodo_rank].copy()
    credito_acum = credito_acumulado_por_cliente(dc)
    df_rank = (
        df_periodo[["cliente", "consumido"]]
        .sort_values("consumido", ascending=False)
        .reset_index(drop=True)
    )
    credito_periodo = df_periodo.set_index("cliente")["credito"]
    df_rank["credito_acum"] = (
        df_rank["cliente"]
        .map(lambda c: credito_periodo.get(c, credito_acum.get(c, 0)))
        .fillna(0)
        .astype(int)
    )
    df_rank.insert(0, "#", range(1, len(df_rank) + 1))

    st.markdown(
        f'<p class="print-only report-meta">Ranking do período: <b>{periodo_rank}</b></p>',
        unsafe_allow_html=True,
    )
    st.markdown(
        f'<p class="report-subsection-title">Ranking — {periodo_rank}</p>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="report-block">', unsafe_allow_html=True)
    plotly_chart_print(chart_consumo_ranking(df_periodo), key=f"rank_{periodo_rank}")
    st.dataframe(
        df_rank.rename(columns={
            "cliente": "Cliente",
            "consumido": "Consumo (kWh)",
            "credito_acum": "Crédito acum. (kWh)",
        }),
        use_container_width=True,
        hide_index=True,
    )
    st.markdown("</div>", unsafe_allow_html=True)

    st.markdown(
        '<p class="report-subsection-title">Histórico de consumo por cliente (kWh)</p>',
        unsafe_allow_html=True,
    )
    st.markdown('<div class="report-block">', unsafe_allow_html=True)
    st.dataframe(
        tabela_consumo_pivot(dc),
        use_container_width=True,
        height=min(520, 80 + 35 * dc["periodo"].nunique()),
    )
    st.caption(
        "Linha *Crédito acum.*: saldo **restante** de cada UC (seção *Resumo do saldo de crédito* "
        f", {periodos[-1]}). A soma dessas contas não deve igualar o *Injetado acumulado* da usina: "
        "parte da energia injetada já foi compensada nas faturas; o crédito é o que ainda sobra por unidade."
    )
    st.markdown("</div>", unsafe_allow_html=True)

# ── Pages ─────────────────────────────────────────────────────────────────────
def page_upload():
    st.header("📤 Carregar relatório")
    st.markdown(
        "Envie todos os PDFs de uma vez — o app **importa automaticamente**. "
        "Períodos já existentes são **ignorados**."
    )

    st.markdown("##### Limpar banco antes de reimportar")
    if not admin_password_configured():
        st.warning(
            f"Defina `{ADMIN_PASSWORD_ENV}` no servidor (Easypanel) para habilitar a limpeza do banco."
        )
    else:
        admin_pwd_clear = st.text_input(
            "Senha de administrador",
            type="password",
            key="admin_pwd_clear_upload",
        )
        if st.button(
            "Limpar todos os dados",
            type="primary",
            disabled=not admin_pwd_clear,
        ):
            if verify_admin_password(admin_pwd_clear):
                clear_all_data()
                st.success("Banco limpo. Selecione os PDFs abaixo.")
                st.rerun()
            else:
                st.error("Senha de administrador incorreta.")

    st.divider()

    uploaded = st.file_uploader(
        "Selecione os arquivos PDF",
        type=["pdf"],
        accept_multiple_files=True,
        label_visibility="collapsed",
    )

    if not uploaded:
        st.session_state.pop("upload_sig", None)
        st.session_state.pop("upload_summary", None)
        return

    upload_sig = tuple(sorted((f.name, f.size) for f in uploaded))
    if upload_sig != st.session_state.get("upload_sig"):
        with st.spinner(f"Importando {len(uploaded)} arquivo(s)..."):
            st.session_state.upload_summary = process_upload_batch(uploaded)
        st.session_state.upload_sig = upload_sig
        st.cache_data.clear()
        st.rerun()

    summary = st.session_state.get("upload_summary", [])
    if summary:
        ok = sum(1 for r in summary if r["Status"].startswith("importado"))
        dup = sum(1 for r in summary if "duplicado" in r["Status"])
        err = len(summary) - ok - dup
        st.success(f"Concluído: {ok} importado(s), {dup} duplicado(s) ignorado(s), {err} erro(s).")
        st.dataframe(pd.DataFrame(summary), use_container_width=True, hide_index=True)
        if st.button("Processar outro lote de arquivos"):
            st.session_state.pop("upload_sig", None)
            st.session_state.pop("upload_summary", None)
            st.rerun()


def page_dashboard():
    dc = load_consumo()
    dg = load_geracao()

    if dc.empty and dg.empty:
        st.header("Dashboard")
        st.info("Nenhum dado ainda. Faça upload de relatórios na aba **Carregar relatório**.")
        return

    inject_dashboard_print_css()
    render_print_hint()
    render_report_header(dc, dg)

    st.markdown('<div class="report-section report-resumo">', unsafe_allow_html=True)
    section_heading("Resumo")
    render_kpis_resumo(dc, dg)
    st.markdown("</div>", unsafe_allow_html=True)

    if not dc.empty:
        st.markdown('<div class="report-section report-consumo">', unsafe_allow_html=True)
        section_heading("1. Consumo da rede")
        st.markdown('<div class="report-block">', unsafe_allow_html=True)
        plotly_chart_print(chart_consumo_historico(dc), key="consumo_hist")
        st.markdown("</div>", unsafe_allow_html=True)
        render_consumo_ranking_tabela(dc)
        st.markdown("</div>", unsafe_allow_html=True)

    if not dg.empty:
        break_cls = " page-break-before" if not dc.empty else ""
        st.markdown(f'<div class="report-section report-geracao{break_cls}">', unsafe_allow_html=True)
        section_heading("2. Geração da planta")
        st.markdown('<div class="report-block">', unsafe_allow_html=True)
        plotly_chart_print(chart_geracao(dg), key="geracao_mes")
        st.markdown("</div>", unsafe_allow_html=True)
        st.markdown('<div class="report-block">', unsafe_allow_html=True)
        plotly_chart_print(chart_sazonalidade(dg), key="geracao_sazon")
        st.markdown("</div>", unsafe_allow_html=True)
        st.markdown('<div class="report-block">', unsafe_allow_html=True)
        plotly_chart_print(chart_anual(dg), key="geracao_anual")
        st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)


def page_dados():
    st.header("🗂️ Dados brutos")
    dc = load_consumo()
    dg = load_geracao()

    tab1, tab2 = st.tabs(["Consumo por cliente", "Geração"])

    with tab1:
        if dc.empty:
            st.info("Sem dados de consumo.")
        else:
            clientes = ["Todos"] + sorted(dc["cliente"].unique().tolist())
            sel = st.selectbox("Filtrar cliente", clientes)
            df_show = dc if sel == "Todos" else dc[dc["cliente"] == sel]
            cols_show = ["periodo","cliente","consumido","injetado","faturado","compensado","credito"]
            st.dataframe(
                df_show[cols_show].sort_values(["periodo","cliente"]).rename(columns={
                    "periodo":"Período","cliente":"Cliente","consumido":"Consumido (kWh)",
                    "injetado":"Injetado (kWh)","faturado":"Faturado (kWh)",
                    "compensado":"Compensado (kWh)","credito":"Crédito (kWh)"
                }),
                use_container_width=True, hide_index=True
            )
            csv = df_show[cols_show].to_csv(index=False).encode("utf-8")
            st.download_button("⬇️ Exportar CSV", csv, "consumo.csv", "text/csv")

    with tab2:
        if dg.empty:
            st.info("Sem dados de geração.")
        else:
            cols_g = ["periodo","injetado_mes","injetado_acum","saldo_ant"]
            st.dataframe(
                dg[cols_g].rename(columns={
                    "periodo":"Período","injetado_mes":"Injetado no mês (kWh)",
                    "injetado_acum":"Acumulado (kWh)","saldo_ant":"Saldo mês ant. (kWh)"
                }),
                use_container_width=True, hide_index=True
            )
            csv_g = dg[cols_g].to_csv(index=False).encode("utf-8")
            st.download_button("⬇️ Exportar CSV", csv_g, "geracao.csv", "text/csv")


def page_admin():
    st.header("Administração")
    conn = get_conn()
    n_c = conn.execute("SELECT COUNT(*) FROM consumo").fetchone()[0]
    n_g = conn.execute("SELECT COUNT(*) FROM geracao").fetchone()[0]
    periodos = conn.execute("SELECT DISTINCT periodo FROM consumo ORDER BY periodo").fetchall()
    conn.close()

    col1, col2 = st.columns(2)
    col1.metric("Registros de consumo", n_c)
    col2.metric("Registros de geração", n_g)
    st.caption("Períodos: " + (", ".join(r[0] for r in periodos) if periodos else "Nenhum"))

    tab_mig, tab_auth, tab_danger = st.tabs(["Migração de dados", "Segurança", "Zona de perigo"])

    with tab_mig:
        st.subheader("Exportar")
        st.markdown(
            "Use o **JSON** para migrar entre ambientes (recomendado no Easypanel). "
            "O **.db** é cópia integral do SQLite."
        )
        export_name = f"microgeracao_{datetime.now().strftime('%Y%m%d')}.json"
        st.download_button(
            "Exportar JSON",
            export_json_bytes(),
            export_name,
            "application/json",
            use_container_width=True,
        )
        if DB_PATH.exists():
            st.download_button(
                "Exportar banco (.db)",
                DB_PATH.read_bytes(),
                f"microgeracao_{datetime.now().strftime('%Y%m%d')}.db",
                "application/octet-stream",
                use_container_width=True,
            )

        st.divider()
        st.subheader("Importar")
        modo = st.radio(
            "Modo de importação (JSON)",
            ["Mesclar (ignora duplicatas)", "Substituir tudo"],
            help="Mesclar mantém registros existentes e adiciona novos. Substituir apaga tudo antes.",
        )
        arquivo_json = st.file_uploader(
            "Arquivo JSON exportado deste app",
            type=["json"],
            key="import_json",
        )
        if arquivo_json and st.button("Importar JSON", type="primary"):
            try:
                payload = json.load(arquivo_json)
                ic, ig, iu, sk = import_json_payload(
                    payload, replace=(modo == "Substituir tudo")
                )
                st.cache_data.clear()
                st.success(
                    f"Importado: {ic} consumo, {ig} geração, {iu} uploads. "
                    f"{sk} duplicatas ignoradas."
                )
            except (json.JSONDecodeError, ValueError, KeyError) as e:
                st.error(f"Erro ao importar: {e}")

        st.divider()
        arquivo_db = st.file_uploader(
            "Arquivo .db (substitui o banco inteiro)",
            type=["db"],
            key="import_db",
        )
        if arquivo_db:
            st.warning("O banco atual será substituído. Um backup `.db.bak` será criado.")
            confirm_db = st.text_input("Digite SUBSTITUIR para confirmar", key="confirm_db")
            if st.button("Importar banco .db", type="primary") and confirm_db == "SUBSTITUIR":
                try:
                    import_db_bytes(arquivo_db.read())
                    st.cache_data.clear()
                    st.success("Banco substituído. Recarregue a página se necessário.")
                    st.rerun()
                except ValueError as e:
                    st.error(str(e))

    with tab_auth:
        st.subheader("Acesso")
        if auth_is_required():
            st.info(f"Login **ativado** (`{REQUIRE_AUTH_ENV}=true`). Senha: **{master_key_source_label()}**")
            st.subheader("Senha do dia")
            if master_key_from_env():
                st.warning(
                    f"`{MASTER_KEY_ENV}` está definida no servidor — a senha diária está desativada "
                    "e vale apenas o valor fixo da variável."
                )
            else:
                hoje_fmt = datetime.now().strftime("%d/%m/%Y")
                st.markdown(
                    f"A senha é **`{DAILY_PASSWORD_PREFIX}` + data (DDMMAA)**. "
                    f"Hoje ({hoje_fmt}): **`{daily_password()}`**"
                )
                st.caption(
                    "Compartilhe a regra com quem precisar de acesso. "
                    "A senha muda à meia-noite; o cookie do navegador vale até o fim do dia."
                )
            if st.button("Sair", use_container_width=True, key="logout_admin"):
                logout()
                st.rerun()
        else:
            st.success(f"Login **desativado** (`{REQUIRE_AUTH_ENV}=false`) — app aberto.")

    with tab_danger:
        with st.expander("Limpar banco de dados"):
            st.warning("Esta ação apaga TODOS os dados. Não pode ser desfeita.")
            if not admin_password_configured():
                st.error(
                    f"Configure `{ADMIN_PASSWORD_ENV}` no Easypanel para habilitar a exclusão."
                )
            else:
                admin_pwd = st.text_input(
                    "Senha de administrador",
                    type="password",
                    key="admin_pwd_clear_db",
                )
                if st.button("Apagar tudo", type="primary", disabled=not admin_pwd):
                    if verify_admin_password(admin_pwd):
                        clear_all_data()
                        st.success("Banco limpo.")
                    else:
                        st.error("Senha de administrador incorreta.")


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    if auth_is_required():
        cookie_manager()
    require_auth()

    with st.sidebar:
        st.markdown("### ☀️ Microgeração Solar")
        st.markdown("**Neoenergia Pernambuco**")
        st.caption("Veronica Barbosa Ximenes da Luz")
        st.divider()

        page = st.radio("Navegação", [
            "📊 Dashboard",
            "📤 Carregar relatório",
            "🗂️ Dados brutos",
            "⚙️ Administração",
        ], label_visibility="collapsed")

        st.divider()
        dc = load_consumo()
        dg = load_geracao()
        if not dc.empty:
            st.caption(f"**Clientes:** {', '.join(sorted(dc['cliente'].unique()))}")
            st.caption(f"**Período:** {dc['periodo'].min()} → {dc['periodo'].max()}")
            st.caption(f"**Meses:** {dc['periodo'].nunique()}")
        else:
            st.caption("Nenhum dado carregado.")

        if auth_is_required():
            if st.button("Sair", use_container_width=True, key="logout_sidebar"):
                logout()
                st.rerun()
        else:
            st.caption("Acesso aberto (sem senha)")

    if page == "📊 Dashboard":
        page_dashboard()
    elif page == "📤 Carregar relatório":
        page_upload()
    elif page == "🗂️ Dados brutos":
        page_dados()
    elif page == "⚙️ Administração":
        page_admin()

if __name__ == "__main__":
    main()
