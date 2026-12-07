import streamlit as st
import plotly.graph_objects as go
import plotly.express as px
import pandas as pd
from datetime import datetime, timedelta, timezone, date
import calendar
import os
import anthropic
from dotenv import load_dotenv

import shopify_test as shopify
import google_ads_campaigns as gads
import importlib
importlib.reload(shopify)  # garante que o Streamlit auto-reload usa a versão atual do módulo

load_dotenv()

REPORT_FILE = "relatorio_smartgr.md"
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
def _compute_cache_version() -> str:
    import hashlib
    files = [shopify.__file__, gads.__file__, __file__]
    h = hashlib.md5()
    for f in files:
        if f:
            h.update(str(os.path.getmtime(f)).encode())
    return h.hexdigest()[:8]

CACHE_VERSION = _compute_cache_version()
PRESETS = [
    "Ontem",
    "Este mês",
    "Últimos 7 dias",
    "Últimos 14 dias",
    "Último mês",
    "Últimos 30 dias",
    "Últimos 90 dias",
    "Período personalizado",
]

st.set_page_config(
    page_title="Smart GR — Performance Dashboard",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown("""
<style>
    .metric-card {
        background: #1e1e2e;
        border: 1px solid #313244;
        border-radius: 12px;
        padding: 20px 24px;
        margin-bottom: 8px;
    }
    .metric-label {
        font-size: 13px;
        color: #a6adc8;
        margin-bottom: 4px;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .metric-value {
        font-size: 28px;
        font-weight: 700;
        color: #cdd6f4;
        margin-bottom: 4px;
    }
    .delta-pos { color: #a6e3a1; font-size: 13px; font-weight: 600; }
    .delta-neg { color: #f38ba8; font-size: 13px; font-weight: 600; }
    .delta-neu { color: #a6adc8; font-size: 13px; }
    .section-title {
        font-size: 16px;
        font-weight: 600;
        color: #cdd6f4;
        margin: 24px 0 12px 0;
        padding-bottom: 6px;
        border-bottom: 1px solid #313244;
    }
    .footer {
        text-align: center;
        color: #6c7086;
        font-size: 12px;
        margin-top: 40px;
        padding-top: 16px;
        border-top: 1px solid #313244;
    }
    .stButton > button {
        background-color: #89b4fa;
        color: #1e1e2e;
        font-weight: 600;
        border: none;
        border-radius: 8px;
        padding: 6px 20px;
    }
    .stButton > button:hover {
        background-color: #b4befe;
        color: #1e1e2e;
    }
    .big-section {
        font-size: 18px;
        font-weight: 700;
        color: #cdd6f4;
        margin: 40px 0 4px 0;
        padding: 12px 20px;
        background: #181825;
        border-left: 5px solid #89b4fa;
        border-radius: 0 8px 8px 0;
    }
    .big-section-shopify { border-left-color: #a6e3a1; }
</style>
""", unsafe_allow_html=True)


@st.cache_data(ttl=86400, show_spinner=False)
def load_brazil_geojson():
    import requests as _req
    url = "https://raw.githubusercontent.com/codeforamerica/click_that_hood/master/public/data/brazil-states.geojson"
    try:
        return _req.get(url, timeout=10).json()
    except Exception:
        return None


def _to_dt(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=timezone.utc)


def _to_dt_end(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=timezone.utc)


def _same_last_year(d: date) -> date:
    try:
        return d.replace(year=d.year - 1)
    except ValueError:  # Feb 29 in leap year → Feb 28
        return d.replace(year=d.year - 1, day=28)


def compute_date_ranges(preset: str, custom_start=None, custom_end=None):
    """Returns (cur_start, cur_end, prev_start, prev_end, ya_start, ya_end).

    prev_* = período imediatamente anterior de mesma duração.
    ya_*   = mesmo período um ano atrás.
    """
    today = datetime.now(timezone.utc).date()
    yesterday = today - timedelta(days=1)

    if preset == "Ontem":
        cs, ce = yesterday, yesterday
        ps, pe = yesterday - timedelta(days=1), yesterday - timedelta(days=1)

    elif preset == "Este mês":
        cs = today.replace(day=1)
        ce = yesterday if yesterday >= cs else cs  # guard for 1st of month
        prev_month_last = cs - timedelta(days=1)  # último dia do mês anterior
        ps = prev_month_last.replace(day=1)        # 1º dia do mês anterior
        pe = ps + timedelta(days=(ce - cs).days)   # mesmo nº de dias

    elif preset == "Últimos 7 dias":
        ce = yesterday
        cs = ce - timedelta(days=6)
        pe = cs - timedelta(days=1)
        ps = pe - timedelta(days=6)

    elif preset == "Últimos 14 dias":
        ce = yesterday
        cs = ce - timedelta(days=13)
        pe = cs - timedelta(days=1)
        ps = pe - timedelta(days=13)

    elif preset == "Último mês":
        first_of_this_month = today.replace(day=1)
        ce = first_of_this_month - timedelta(days=1)  # último dia do mês passado
        cs = ce.replace(day=1)                         # 1º dia do mês passado
        prev_month_last = cs - timedelta(days=1)       # último dia de 2 meses atrás
        ps = prev_month_last.replace(day=1)
        pe = prev_month_last

    elif preset == "Últimos 30 dias":
        ce = yesterday
        cs = ce - timedelta(days=29)
        pe = cs - timedelta(days=1)
        ps = pe - timedelta(days=29)

    elif preset == "Últimos 90 dias":
        ce = yesterday
        cs = ce - timedelta(days=89)
        pe = cs - timedelta(days=1)
        ps = pe - timedelta(days=89)

    else:  # Período personalizado
        cs = custom_start or (today - timedelta(days=30))
        ce = custom_end or yesterday
        n = (ce - cs).days
        pe = cs - timedelta(days=1)
        ps = pe - timedelta(days=n)

    ya_s, ya_e = _same_last_year(cs), _same_last_year(ce)
    return _to_dt(cs), _to_dt_end(ce), _to_dt(ps), _to_dt_end(pe), _to_dt(ya_s), _to_dt_end(ya_e)


@st.cache_data(ttl=3600, show_spinner=False)
def load_data(cur_start_iso: str, cur_end_iso: str, prev_start_iso: str, prev_end_iso: str, cache_version: str = CACHE_VERSION):
    cur_start = datetime.fromisoformat(cur_start_iso)
    cur_end = datetime.fromisoformat(cur_end_iso)
    prev_start = datetime.fromisoformat(prev_start_iso)
    prev_end = datetime.fromisoformat(prev_end_iso)

    shopify_cur = shopify.get_period_data(cur_start, cur_end)
    shopify_prev = shopify.get_period_data(prev_start, prev_end)
    gads_cur = gads.get_period_data(
        cur_start.replace(tzinfo=None), cur_end.replace(tzinfo=None)
    )
    gads_prev = gads.get_period_data(
        prev_start.replace(tzinfo=None), prev_end.replace(tzinfo=None)
    )
    full_cur = shopify.get_full_period_data(cur_start, cur_end)
    full_prev = shopify.get_full_period_data(prev_start, prev_end)
    abandoned_cur = shopify.get_abandoned_cart_data(
        cur_start, cur_end,
        completed_orders_all=full_cur["total_orders"],
        completed_orders_google=shopify_cur["google_orders"],
        completed_orders_sem_comercial=full_cur["orders_sem_comercial"],
    )
    abandoned_prev = shopify.get_abandoned_cart_data(
        prev_start, prev_end,
        completed_orders_all=full_prev["total_orders"],
        completed_orders_google=shopify_prev["google_orders"],
        completed_orders_sem_comercial=full_prev["orders_sem_comercial"],
    )
    return shopify_cur, shopify_prev, gads_cur, gads_prev, full_cur, full_prev, abandoned_cur, abandoned_prev


@st.cache_data(ttl=3600, show_spinner=False)
def load_yago_data(ya_start_iso: str, ya_end_iso: str, cache_version: str = CACHE_VERSION):
    ya_start = datetime.fromisoformat(ya_start_iso)
    ya_end = datetime.fromisoformat(ya_end_iso)
    shopify_ya = shopify.get_period_data(ya_start, ya_end)
    gads_ya = gads.get_period_data(ya_start.replace(tzinfo=None), ya_end.replace(tzinfo=None))
    full_ya = shopify.get_full_period_data(ya_start, ya_end)
    return shopify_ya, gads_ya, full_ya


@st.cache_data(ttl=43200, show_spinner=False)
def load_monthly_shopify(cache_version: str = CACHE_VERSION):
    """Monthly Shopify totals from Oct 2025 to current month."""
    start = datetime(2025, 10, 1, tzinfo=timezone.utc)
    end   = datetime.now(timezone.utc)
    return shopify.get_monthly_shopify_data(start, end)


@st.cache_data(ttl=43200, show_spinner=False)
def load_monthly_gads(cache_version: str = CACHE_VERSION):
    """Monthly Google Ads totals from Oct 2025 to current month."""
    start = datetime(2025, 10, 1)
    end = datetime.now().replace(day=1) + timedelta(days=31)
    end = end.replace(day=1) - timedelta(days=1)  # last day of current month
    return gads.get_monthly_data(start, end)


def pct(current, previous):
    if not previous:
        return None
    return (current - previous) / previous * 100


def _fmt_brl(value: float) -> str:
    """Format float as Brazilian number: 1.234.567,89"""
    s = f"{value:,.2f}"  # US: "1,234,567.89"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def metric_card(label, value, delta_val, prefix="R$ ", fmt=",.0f", inverse=False, suffix="", delta_ya=None):
    if delta_val is None:
        delta_html = '<span class="delta-neu">— sem dados anteriores</span>'
    else:
        sign = "+" if delta_val >= 0 else ""
        css = "delta-pos" if (delta_val >= 0) != inverse else "delta-neg"
        arrow = "▲" if delta_val >= 0 else "▼"
        delta_html = f'<span class="{css}">{arrow} {sign}{delta_val:.1f}% vs período anterior</span>'

    ya_html = ""
    if delta_ya is not None:
        sign = "+" if delta_ya >= 0 else ""
        css = "delta-pos" if (delta_ya >= 0) != inverse else "delta-neg"
        arrow = "▲" if delta_ya >= 0 else "▼"
        ya_html = f'<br><span class="{css}" style="font-size:11px;">{arrow} {sign}{delta_ya:.1f}% vs ano anterior</span>'

    val_str = f"R$ {_fmt_brl(value)}" if prefix == "R$ " else f"{prefix}{value:{fmt}}{suffix}"
    st.markdown(f"""
    <div class="metric-card">
        <div class="metric-label">{label}</div>
        <div class="metric-value">{val_str}</div>
        {delta_html}{ya_html}
    </div>
    """, unsafe_allow_html=True)


_PT_MONTHS = ["jan", "fev", "mar", "abr", "mai", "jun",
              "jul", "ago", "set", "out", "nov", "dez"]


def monthly_gads_chart(monthly_data: list):
    """Combo chart: barras para Conversão, linha para Custo, linha+eixo-dir para ROAS."""
    if not monthly_data:
        return go.Figure()

    # Sort ascending (oldest → newest, left → right)
    data = sorted(monthly_data, key=lambda m: m["month"])

    labels = []
    for m in data:
        ym = m["month"][:7]
        y, mo = int(ym[:4]), int(ym[5:7])
        labels.append(f"{_PT_MONTHS[mo - 1]}/{y}")

    revenues  = [m["revenue"] for m in data]
    costs     = [m["cost"]    for m in data]
    roas_vals = [m["roas"]    for m in data]

    fig = go.Figure()

    # Barras — Valor de Conversão (eixo esquerdo)
    fig.add_trace(go.Bar(
        name="Valor de Conversão (R$)",
        x=labels, y=revenues,
        marker_color="#00b4d8",
        opacity=0.85,
        hovertemplate="<b>%{x}</b><br>Conversão: R$ %{y:,.0f}<extra></extra>",
        yaxis="y1",
    ))

    # Linha — Custo (eixo esquerdo, mesma escala)
    fig.add_trace(go.Scatter(
        name="Custo (R$)",
        x=labels, y=costs,
        mode="lines+markers+text",
        line=dict(color="#e040fb", width=2.5),
        marker=dict(size=7),
        text=[f"R$ {v/1000:.1f}k" for v in costs],
        textposition="top center",
        hovertemplate="<b>%{x}</b><br>Custo: R$ %{y:,.0f}<extra></extra>",
        yaxis="y1",
    ))

    # Linha — ROAS (eixo direito)
    fig.add_trace(go.Scatter(
        name="ROAS",
        x=labels, y=roas_vals,
        mode="lines+markers+text",
        line=dict(color="#f9e2af", width=2.5, dash="dot"),
        marker=dict(size=7),
        text=[f"{v:.1f}x" for v in roas_vals],
        textposition="top center",
        hovertemplate="<b>%{x}</b><br>ROAS: %{y:.1f}x<extra></extra>",
        yaxis="y2",
    ))

    fig.update_layout(
        height=420,
        yaxis=dict(
            title="Valor (R$)",
            tickformat=",.0f",
            gridcolor="rgba(255,255,255,0.08)",
        ),
        yaxis2=dict(
            title="ROAS",
            overlaying="y",
            side="right",
            showgrid=False,
            tickformat=".1f",
            range=[0, max(roas_vals) * 1.4] if roas_vals else [0, 50],
        ),
        xaxis=dict(tickangle=-30),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=10, r=80, t=50, b=60),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#cdd6f4"),
        bargap=0.3,
    )
    return fig


def _int_br(v) -> str:
    return f"{round(v):,}".replace(",", ".")


def _pct_br(v) -> str:
    return f"{v:.2f}".replace(".", ",") + "%"


def _gads_funnel_html(gads_cur) -> str:
    """Do anúncio à venda: bars on a log scale so every stage stays visible."""
    import math
    imp, clicks, sales, revenue = (gads_cur["impressions"], gads_cur["clicks"],
                                   gads_cur["conversions"], gads_cur["revenue"])
    top = math.log10(max(imp, 10))

    def width(v):
        return max(8, math.log10(max(v, 1)) / top * 100)

    ctr = clicks / imp * 100 if imp else 0
    conv = sales / clicks * 100 if clicks else 0
    rows = [
        ("Impressões", _int_br(imp), "vezes em que um anúncio apareceu", width(imp), "#1e1e2e"),
        ("Cliques", _int_br(clicks), f"{_pct_br(ctr)} de quem viu clicou", width(clicks), "#1e1e2e"),
        ("Vendas", _int_br(sales), f"{_pct_br(conv)} dos cliques viraram venda", width(sales), "#1e1e2e"),
        ("Receita", f"R$ {_int_br(revenue)}", "", 20, "#f9d45c"),
    ]
    html = ['<div style="font-size:18px;font-weight:700;margin-bottom:10px;">Do anúncio à venda</div>']
    for label, value, note, w, color in rows:
        html.append(
            '<div style="display:grid;grid-template-columns:30% 1fr auto;align-items:center;'
            'column-gap:12px;margin-top:12px;">'
            f'<div style="font-size:14px;">{label}</div>'
            f'<div><div style="background:{color};height:24px;border-radius:3px;width:{w:.0f}%;"></div></div>'
            f'<div style="font-size:18px;font-weight:700;text-align:right;white-space:nowrap;">{value}</div>'
            '</div>'
        )
        if note:
            html.append(f'<div style="margin-left:calc(30% + 12px);font-size:12px;color:#6c7086;">{note}</div>')
    return "".join(html)


def _shopify_funnel_html(title, ab, orders) -> str:
    rows = [
        ("Carrinhos criados", _int_br(ab["count"] + orders)),
        ("Preencheram dados de entrega", _int_br(ab["funnel"]["checkout"]["count"] + orders)),
        ("Compraram", _int_br(orders)),
    ]
    total = ab["count"] + orders
    rows.append(("Taxa de conversão (compras ÷ carrinhos)", _pct_br(orders / total * 100 if total else 0)))
    html = [f'<div style="font-size:18px;font-weight:700;margin-bottom:6px;">{title}</div>']
    for label, value in rows:
        html.append(
            '<div style="display:flex;justify-content:space-between;padding:12px 4px;'
            'border-bottom:1px solid rgba(108,112,134,0.25);font-size:15px;">'
            f'<span>{label}</span><span style="font-weight:600;">{value}</span></div>'
        )
    return "".join(html)


def render_funnels(full_cur, abandoned_cur, gads_cur):
    st.markdown('<div class="section-title">Funis de Conversão</div>', unsafe_allow_html=True)
    col1, col2, col3 = st.columns(3, gap="large")
    shopify_funnels = [
        (col1, "🛍️ Shopify — Total", abandoned_cur.get("all"),
         full_cur["total_orders"], full_cur["gross_revenue"]),
        (col2, "🛍️ Shopify — Sem Comercial", abandoned_cur.get("sem_comercial"),
         full_cur["orders_sem_comercial"], full_cur["revenue_sem_comercial"]),
    ]
    for col, title, ab, orders, revenue in shopify_funnels:
        with col:
            if not ab:
                st.info("Dados de carrinhos indisponíveis no período.")
                continue
            st.markdown(_shopify_funnel_html(title, ab, orders), unsafe_allow_html=True)
            st.caption(f"Receita: R$ {_fmt_brl(revenue)}")
    with col3:
        st.markdown(_gads_funnel_html(gads_cur), unsafe_allow_html=True)
        st.caption("Dados da plataforma Google Ads.")

    st.caption(
        "Shopify: carrinhos criados = checkouts abandonados + pedidos pagos (sessões no site não estão disponíveis "
        "pela API deste app). \"Sem Comercial\" exclui os links de afiliados com utm_source=comercial."
    )


def monthly_shopify_chart(monthly_data: list):
    """Combo chart: barras Receita, linhas Novos/Recorrentes (eixo dir), linha Ticket Médio."""
    if not monthly_data:
        return go.Figure()

    data = sorted(monthly_data, key=lambda m: m["month"])
    labels   = [f"{_PT_MONTHS[int(m['month'][5:7]) - 1]}/{m['month'][:4]}" for m in data]
    revenues = [m["revenue"]            for m in data]
    new_c    = [m["new_customers"]      for m in data]
    ret_c    = [m["returning_customers"] for m in data]
    aov      = [m["aov"]                for m in data]

    fig = go.Figure()

    # Barras — Receita (eixo esquerdo)
    fig.add_trace(go.Bar(
        name="Receita (R$)",
        x=labels, y=revenues,
        marker_color="#a6e3a1",
        opacity=0.8,
        hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.0f}<extra></extra>",
        yaxis="y1",
    ))

    # Linha — Novos Clientes (eixo direito)
    fig.add_trace(go.Scatter(
        name="Novos Clientes",
        x=labels, y=new_c,
        mode="lines+markers+text",
        line=dict(color="#89b4fa", width=2.5),
        marker=dict(size=7),
        text=[str(v) for v in new_c],
        textposition="top center",
        hovertemplate="<b>%{x}</b><br>Novos: %{y}<extra></extra>",
        yaxis="y2",
    ))

    # Linha — Clientes Recorrentes (eixo direito)
    fig.add_trace(go.Scatter(
        name="Recorrentes",
        x=labels, y=ret_c,
        mode="lines+markers+text",
        line=dict(color="#f9e2af", width=2.5),
        marker=dict(size=7),
        text=[str(v) for v in ret_c],
        textposition="top center",
        hovertemplate="<b>%{x}</b><br>Recorrentes: %{y}<extra></extra>",
        yaxis="y2",
    ))

    # Linha tracejada — Ticket Médio (eixo direito, escala própria via y3)
    fig.add_trace(go.Scatter(
        name="Ticket Médio (R$)",
        x=labels, y=aov,
        mode="lines+markers+text",
        line=dict(color="#cba6f7", width=2, dash="dot"),
        marker=dict(size=6, symbol="diamond"),
        text=[f"R${v:,.0f}" for v in aov],
        textposition="bottom center",
        hovertemplate="<b>%{x}</b><br>Ticket Médio: R$ %{y:,.0f}<extra></extra>",
        yaxis="y3",
    ))

    max_customers = max((max(new_c, default=0), max(ret_c, default=0)), default=1)

    fig.update_layout(
        height=440,
        yaxis=dict(title="Receita (R$)", tickformat=",.0f",
                   gridcolor="rgba(255,255,255,0.08)"),
        yaxis2=dict(title="Clientes", overlaying="y", side="right",
                    showgrid=False, range=[0, max_customers * 1.5]),
        yaxis3=dict(overlaying="y", side="right", showgrid=False,
                    showticklabels=False,
                    range=[0, max(aov, default=1) * 3] if aov else [0, 1000]),
        xaxis=dict(tickangle=-30),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=10, r=80, t=50, b=60),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#cdd6f4"),
        bargap=0.3,
    )
    return fig


def campaign_chart(gads_cur, gads_prev):
    active = sorted(
        [c for c in gads_cur["campaigns"] if c["cost"] > 0],
        key=lambda c: c["revenue"], reverse=True
    )
    prev_map = {c["name"]: c for c in gads_prev["campaigns"]}

    names = [c["name"][:35] + "…" if len(c["name"]) > 35 else c["name"] for c in active]
    gastos = [c["cost"] for c in active]
    receitas = [c["revenue"] for c in active]
    roas = [c["roas"] for c in active]
    prev_roas = [prev_map.get(c["name"], {}).get("roas", 0) for c in active]

    fig = go.Figure()
    fig.add_trace(go.Bar(
        name="Gasto (R$)",
        y=names,
        x=gastos,
        orientation="h",
        marker_color="#89b4fa",
        hovertemplate="<b>%{y}</b><br>Gasto: R$ %{x:,.2f}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        name="Receita atribuída (R$)",
        y=names,
        x=receitas,
        orientation="h",
        marker_color="#a6e3a1",
        hovertemplate="<b>%{y}</b><br>Receita: R$ %{x:,.2f}<br>ROAS: %{customdata:.2f}x<extra></extra>",
        customdata=roas,
    ))

    fig.update_layout(
        barmode="group",
        paper_bgcolor="#1e1e2e",
        plot_bgcolor="#1e1e2e",
        font=dict(color="#cdd6f4", size=12),
        legend=dict(
            orientation="h",
            yanchor="bottom", y=1.02,
            xanchor="right", x=1,
            bgcolor="rgba(0,0,0,0)",
        ),
        xaxis=dict(
            title="R$",
            tickprefix="R$ ",
            gridcolor="#313244",
            tickformat=",.0f",
        ),
        yaxis=dict(autorange="reversed", gridcolor="#313244"),
        height=max(300, len(active) * 52),
        margin=dict(l=10, r=20, t=10, b=40),
    )
    return fig


def products_dataframe(shopify_cur, shopify_prev):
    prev_map = {name: s for name, s in shopify_prev["products"]}
    rows = []
    for i, (name, s) in enumerate(shopify_cur["products"], 1):
        prev = prev_map.get(name, {"quantity": 0, "revenue": 0.0})
        ticket = s["revenue"] / s["quantity"] if s["quantity"] else 0
        var = pct(s["quantity"], prev["quantity"])
        rows.append({
            "#": i,
            "Produto": name,
            "Qtd": s["quantity"],
            "Receita": s["revenue"],
            "Ticket Médio": ticket,
            "Var. Qtd": var,
        })
    return pd.DataFrame(rows)


_SUMMARY_SYSTEM = (
    "Você escreve o resumo executivo de um relatório de performance para o cliente Smart GR, "
    "e-commerce de produtos para estética médica e microagulhamento. A partir dos dados, escreva "
    "de 3 a 5 tópicos em português, uma frase curta cada, com o número principal em negrito. "
    "Destaque os resultados positivos e termine com uma oportunidade concreta de crescimento em R$. "
    "Não mencione quedas, pioras, custos que subiram, desperdício de verba nem campanhas com desempenho fraco. "
    "Use somente os números fornecidos e não invente dados. Responda apenas com a lista em markdown."
)


def _delta_txt(cur, prev):
    v = pct(cur, prev)
    return "sem comparação" if v is None else f"{v:+.1f}% vs período anterior"


def build_summary_facts(period_label, shopify_cur, shopify_prev, gads_cur, gads_prev,
                        full_cur, full_prev, abandoned_cur):
    lines = [f"Período: {period_label}"]
    lines.append(
        f"Google Ads: investimento R$ {gads_cur['cost']:,.2f} ({_delta_txt(gads_cur['cost'], gads_prev['cost'])}); "
        f"receita atribuída R$ {gads_cur['revenue']:,.2f} ({_delta_txt(gads_cur['revenue'], gads_prev['revenue'])}); "
        f"ROAS {gads_cur['roas']:.1f}x ({_delta_txt(gads_cur['roas'], gads_prev['roas'])}); "
        f"CPA R$ {gads_cur['cpa']:,.2f} ({_delta_txt(gads_cur['cpa'], gads_prev['cpa'])})."
    )
    lines.append(
        f"Loja (todos os canais): receita bruta R$ {full_cur['gross_revenue']:,.2f} "
        f"({_delta_txt(full_cur['gross_revenue'], full_prev['gross_revenue'])}); "
        f"pedidos {full_cur['total_orders']} ({_delta_txt(full_cur['total_orders'], full_prev['total_orders'])}); "
        f"ticket médio R$ {full_cur['avg_ticket']:,.2f}."
    )
    cd = full_cur.get("customer_data") or {}
    if cd:
        lines.append(f"Clientes novos: {cd.get('new_count', 0)}; recorrentes: {cd.get('returning_count', 0)}.")
    active = [c for c in gads_cur["campaigns"] if c["cost"] > 0]
    if active:
        best = max(active, key=lambda c: c["roas"])
        lines.append(f"Melhor campanha: {best['name']} (ROAS {best['roas']:.1f}x).")
    ab = (abandoned_cur or {}).get("all")
    if ab and ab["count"]:
        stage = ab["funnel"]["checkout"]
        lines.append(f"Carrinhos abandonados: {ab['count']} (R$ {ab['potential_revenue']:,.2f}); "
                     f"{stage['count']} deles já tinham preenchido os dados de entrega "
                     f"(R$ {stage['potential_revenue']:,.2f}).")
    return "\n".join(lines)


@st.cache_data(ttl=3600, show_spinner=False)
def generate_executive_summary(facts: str):
    """Short Claude-written highlights; cached per unique set of facts."""
    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    response = client.beta.messages.create(
        model="claude-opus-5-5",
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        extra_body={"fallbacks": "default", "output_config": {"effort": "low"}},
        system=_SUMMARY_SYSTEM,
        messages=[{"role": "user", "content": facts}],
    )
    if response.stop_reason == "refusal":
        return None
    return "".join(b.text for b in response.content if b.type == "text").strip() or None


def generate_claude_analysis(shopify_cur, shopify_prev, gads_cur, gads_prev):
    import analyze
    data_report = analyze.build_report_data(shopify_cur, shopify_prev, gads_cur, gads_prev)

    client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
    full = ""

    with client.messages.stream(
        model="claude-sonnet-4-6",
        max_tokens=4096,
        system=[{
            "type": "text",
            "text": "Você é um especialista em performance de Google Ads e e-commerce para o mercado brasileiro. Produza análises precisas, baseadas em dados, em português.",
            "cache_control": {"type": "ephemeral"},
        }],
        messages=analyze.build_messages(data_report),
    ) as stream:
        for text in stream.text_stream:
            full += text

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    with open(REPORT_FILE, "w", encoding="utf-8") as f:
        f.write(f"# Relatório Smart GR — Gerado em {now_str}\n\n{full}")

    return full, now_str


def render_channel_table(channels_cur, channels_prev, channels_ya=None):
    if not channels_cur:
        st.info("Nenhum dado de canal disponível para o período.")
        return
    prev_map = {c["canal"]: c for c in (channels_prev or [])}
    ya_map = {c["canal"]: c for c in (channels_ya or [])}
    rows = []
    for ch in channels_cur:
        prev = prev_map.get(ch["canal"], {})
        ya = ya_map.get(ch["canal"], {})
        row = {
            "Canal": ch["canal"],
            "Tipo": ch["tipo"],
            "Pedidos": ch["orders"],
            "Vendas (R$)": ch["revenue"],
            "AOV": ch["aov"],
            "% das Vendas": ch["pct_revenue"],
            "Novos Clientes": ch["new_customers"],
            "Recorrentes": ch["returning_customers"],
            "_var": pct(ch["orders"], prev.get("orders")) if prev else None,
        }
        if channels_ya is not None:
            row["_var_ya"] = pct(ch["orders"], ya.get("orders")) if ya else None
        rows.append(row)
    df = pd.DataFrame(rows).sort_values("Vendas (R$)", ascending=False).reset_index(drop=True)
    df["% das Vendas"] = df["% das Vendas"].apply(lambda v: f"{v:.1f}%")
    df["Var. Pedidos"] = df["_var"].apply(_var_str)
    df.drop(columns=["_var"], inplace=True)
    if "_var_ya" in df.columns:
        df["Var% Ano Ant."] = df["_var_ya"].apply(_var_str)
        df.drop(columns=["_var_ya"], inplace=True)
    st.dataframe(
        df,
        column_config={
            "Pedidos": st.column_config.NumberColumn("Pedidos", format="%d"),
            "Vendas (R$)": st.column_config.NumberColumn("Vendas (R$)", format="R$ %.2f"),
            "AOV": st.column_config.NumberColumn("AOV", format="R$ %.2f"),
            "Novos Clientes": st.column_config.NumberColumn("Novos Clientes", format="%d"),
            "Recorrentes": st.column_config.NumberColumn("Recorrentes", format="%d"),
        },
        use_container_width=True,
        hide_index=True,
    )


def _var_str(v):
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return "—"
    return f"+{v:.1f}%" if v >= 0 else f"{v:.1f}%"


def render_geo_tables(shopify_cur, shopify_prev, shopify_ya=None):
    states_cur = shopify_cur.get("geo_states", [])
    states_prev = {s["state_code"]: s for s in shopify_prev.get("geo_states", [])}
    states_ya = {s["state_code"]: s for s in (shopify_ya or {}).get("geo_states", [])}
    cities_cur = shopify_cur.get("geo_cities", [])
    cities_prev = {(c["city"], c["state_code"]): c for c in shopify_prev.get("geo_cities", [])}
    cities_ya = {(c["city"], c["state_code"]): c for c in (shopify_ya or {}).get("geo_cities", [])}

    _geo_col_cfg = {
        "Pedidos": st.column_config.NumberColumn("Pedidos", format="%d"),
        "Receita Google Ads": st.column_config.NumberColumn("Receita Google Ads", format="R$ %.2f"),
        "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
        "% do Total": st.column_config.NumberColumn("% do Total", format="%.1f%%"),
    }

    st.markdown('<div class="section-title">Top 10 Estados — Pedidos Google Ads</div>', unsafe_allow_html=True)
    if states_cur:
        rows = []
        for s in states_cur:
            prev = states_prev.get(s["state_code"], {})
            ya = states_ya.get(s["state_code"], {})
            row = {
                "Estado": s["state"],
                "UF": s["state_code"],
                "Pedidos": s["orders"],
                "Receita Google Ads": s["revenue"],
                "Ticket Médio": s["aov"],
                "% do Total": s["pct"],
                "Var. Pedidos": _var_str(pct(s["orders"], prev.get("orders")) if prev else None),
            }
            if shopify_ya is not None:
                row["Var% Ano Ant."] = _var_str(pct(s["orders"], ya.get("orders")) if ya else None)
            rows.append(row)
        df_states = pd.DataFrame(rows).sort_values("Receita Google Ads", ascending=False).reset_index(drop=True)
        st.dataframe(df_states, column_config=_geo_col_cfg, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum dado geográfico disponível para o período selecionado.")

    st.markdown('<div class="section-title">Top 40 Cidades — Pedidos Google Ads</div>', unsafe_allow_html=True)
    if cities_cur:
        rows = []
        for c in cities_cur:
            prev = cities_prev.get((c["city"], c["state_code"]), {})
            ya = cities_ya.get((c["city"], c["state_code"]), {})
            row = {
                "Cidade": c["city"],
                "UF": c["state_code"],
                "Pedidos": c["orders"],
                "Receita Google Ads": c["revenue"],
                "Ticket Médio": c["aov"],
                "% do Total": c["pct"],
                "Var. Pedidos": _var_str(pct(c["orders"], prev.get("orders")) if prev else None),
            }
            if shopify_ya is not None:
                row["Var% Ano Ant."] = _var_str(pct(c["orders"], ya.get("orders")) if ya else None)
            rows.append(row)
        df_cities = pd.DataFrame(rows).sort_values("Receita Google Ads", ascending=False).reset_index(drop=True)
        st.dataframe(df_cities, column_config=_geo_col_cfg, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum dado geográfico disponível para o período selecionado.")


def render_shopify_full_section(full_cur, full_prev, full_ya=None, preset=None, cur_start=None, cur_end=None):
    st.markdown(
        '<div class="big-section" style="border-left-color: #cba6f7;">📊 Shopify — Visão Completa</div>',
        unsafe_allow_html=True,
    )

    def _ya(key):
        """Value from year-ago data or None."""
        return full_ya[key] if full_ya else None

    def _ya_cust(key):
        return full_ya["customer_data"][key] if full_ya else None

    # ── 1. VISÃO GERAL ─────────────────────────────────────────────────
    st.markdown('<div class="section-title">1. Visão Geral</div>', unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        metric_card(
            "Receita Bruta",
            full_cur["gross_revenue"],
            pct(full_cur["gross_revenue"], full_prev["gross_revenue"]),
            delta_ya=pct(full_cur["gross_revenue"], _ya("gross_revenue")),
        )
    with c2:
        metric_card(
            "Receita Líquida",
            full_cur["net_revenue"],
            pct(full_cur["net_revenue"], full_prev["net_revenue"]),
            delta_ya=pct(full_cur["net_revenue"], _ya("net_revenue")),
        )
    with c3:
        metric_card(
            "Cancelamentos",
            full_cur["cancelled_count"],
            pct(full_cur["cancelled_count"], full_prev["cancelled_count"]),
            prefix="", fmt=",d", inverse=True,
            delta_ya=pct(full_cur["cancelled_count"], _ya("cancelled_count")),
        )
        st.caption(f"Valor: R$ {_fmt_brl(full_cur['cancelled_revenue'])}")
    with c4:
        metric_card(
            "Reembolsos",
            full_cur["refund_count"],
            pct(full_cur["refund_count"], full_prev["refund_count"]),
            prefix="", fmt=",d", inverse=True,
            delta_ya=pct(full_cur["refund_count"], _ya("refund_count")),
        )
        st.caption(f"Valor: R$ {_fmt_brl(full_cur['refund_total'])}")

    # ── Histórico Mensal Shopify ───────────────────────────────────────
    st.markdown('<div class="section-title">Histórico Mensal — Receita, Clientes e Ticket Médio</div>', unsafe_allow_html=True)
    monthly_sh = load_monthly_shopify()
    if monthly_sh:
        st.plotly_chart(monthly_shopify_chart(monthly_sh), use_container_width=True)
    else:
        st.info("Dados históricos mensais não disponíveis.")

    # ── Tendência Diária ───────────────────────────────────────────────
    st.markdown('<div class="section-title">Tendência Diária de Receita</div>', unsafe_allow_html=True)
    daily = full_cur.get("daily_trend", [])
    daily_prev = full_prev.get("daily_trend", [])
    if daily:
        fig_trend = go.Figure()
        fig_trend.add_trace(go.Scatter(
            x=[r["date"] for r in daily],
            y=[r["revenue"] for r in daily],
            mode="lines+markers",
            name="Período atual",
            line=dict(color="#89b4fa", width=2),
            marker=dict(size=5),
            hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.2f}<extra></extra>",
        ))
        if daily_prev:
            fig_trend.add_trace(go.Scatter(
                x=[r["date"] for r in daily_prev],
                y=[r["revenue"] for r in daily_prev],
                mode="lines",
                name="Período anterior",
                line=dict(color="#6c7086", width=1.5, dash="dot"),
                hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.2f}<extra></extra>",
            ))
        fig_trend.update_layout(
            paper_bgcolor="#1e1e2e", plot_bgcolor="#1e1e2e",
            font=dict(color="#cdd6f4", size=12),
            yaxis=dict(tickprefix="R$ ", gridcolor="#313244", tickformat=",.0f"),
            xaxis=dict(gridcolor="#313244"),
            legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1, bgcolor="rgba(0,0,0,0)"),
            height=300, margin=dict(l=10, r=10, t=30, b=40),
        )
        st.plotly_chart(fig_trend, use_container_width=True)

    # ── Projeção do Mês ────────────────────────────────────────────────
    if preset == "Este mês" and daily and cur_start and cur_end:
        today = datetime.now(timezone.utc).date()
        days_elapsed = (today - cur_start.date()).days + 1
        days_in_month = calendar.monthrange(today.year, today.month)[1]
        days_remaining = days_in_month - days_elapsed
        if days_elapsed > 0 and days_remaining > 0:
            daily_avg = full_cur["gross_revenue"] / days_elapsed
            projection = full_cur["gross_revenue"] + daily_avg * days_remaining
            st.markdown('<div class="section-title">Projeção de Fechamento do Mês</div>', unsafe_allow_html=True)
            c1, c2, c3 = st.columns(3)
            with c1:
                metric_card("Receita até hoje", full_cur["gross_revenue"],
                            pct(full_cur["gross_revenue"], full_prev["gross_revenue"]))
            with c2:
                metric_card("Média diária", daily_avg, None)
                st.caption(f"Baseado em {days_elapsed} dias")
            with c3:
                metric_card("Projeção de fechamento", projection,
                            pct(projection, full_prev["gross_revenue"]))
                st.caption(f"Faltam {days_remaining} dias no mês")

    # ── 2. CLIENTES ────────────────────────────────────────────────────
    st.markdown('<div class="section-title">2. Clientes</div>', unsafe_allow_html=True)

    cust_cur = full_cur["customer_data"]
    cust_prev = full_prev["customer_data"]

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        metric_card(
            "Novos Clientes",
            cust_cur["new_count"],
            pct(cust_cur["new_count"], cust_prev["new_count"]),
            prefix="", fmt=",d",
            delta_ya=pct(cust_cur["new_count"], _ya_cust("new_count")),
        )
        st.caption(f"{cust_cur['new_pct']:.1f}% do total de clientes")
    with c2:
        metric_card(
            "Clientes Recorrentes",
            cust_cur["returning_count"],
            pct(cust_cur["returning_count"], cust_prev["returning_count"]),
            prefix="", fmt=",d",
            delta_ya=pct(cust_cur["returning_count"], _ya_cust("returning_count")),
        )
        st.caption(f"{cust_cur['returning_pct']:.1f}% do total de clientes")
    with c3:
        metric_card(
            "Taxa de Recompra",
            cust_cur["repurchase_rate"],
            pct(cust_cur["repurchase_rate"], cust_prev["repurchase_rate"]),
            prefix="", fmt=".1f", suffix="%",
            delta_ya=pct(cust_cur["repurchase_rate"], _ya_cust("repurchase_rate")),
        )
        st.caption("Clientes com mais de 1 pedido no período")
    with c4:
        metric_card(
            "LTV Médio",
            cust_cur["avg_ltv"],
            pct(cust_cur["avg_ltv"], cust_prev["avg_ltv"]),
            delta_ya=pct(cust_cur["avg_ltv"], _ya_cust("avg_ltv")),
        )
        st.caption("Receita total histórica / clientes únicos")

    st.markdown('<div class="section-title">Top 100 Clientes por Receita</div>', unsafe_allow_html=True)
    top100 = cust_cur.get("top_100", [])
    if top100:
        rows = []
        for i, c in enumerate(top100, 1):
            orders_n = c["order_count"]
            rows.append({
                "#": i,
                "Nome": c["name"],
                "E-mail": c["email"],
                "Pedidos": orders_n,
                "Receita Total": c["total_revenue"],
                "Ticket Médio": c["total_revenue"] / orders_n if orders_n else 0.0,
                "Último Pedido": c["last_order"][:10] if c.get("last_order") else "—",
                "Tipo": "Novo" if c["is_new"] else "Recorrente",
            })
        df_cust = pd.DataFrame(rows)
        st.dataframe(
            df_cust,
            column_config={
                "#": st.column_config.NumberColumn("#", format="%d", width="small"),
                "Pedidos": st.column_config.NumberColumn("Pedidos", format="%d"),
                "Receita Total": st.column_config.NumberColumn("Receita Total", format="R$ %.2f"),
                "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
            },
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Nenhum dado de clientes disponível para o período.")

    # ── RFM ────────────────────────────────────────────────────────────
    st.markdown('<div class="section-title">Segmentação RFM de Clientes</div>', unsafe_allow_html=True)
    rfm_data = full_cur.get("rfm", [])
    if rfm_data:
        df_rfm = pd.DataFrame(rfm_data)
        col_rfm, col_rfm_bar = st.columns([2, 3])
        with col_rfm:
            st.dataframe(
                df_rfm.rename(columns={
                    "segmento": "Segmento", "clientes": "Clientes",
                    "receita": "Receita (R$)", "ticket_medio": "Ticket Médio",
                    "pedidos_medio": "Pedidos Médio", "recencia_media": "Recência Média (dias)",
                }),
                column_config={
                    "Clientes": st.column_config.NumberColumn("Clientes", format="%d"),
                    "Receita (R$)": st.column_config.NumberColumn("Receita (R$)", format="R$ %.2f"),
                    "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
                    "Pedidos Médio": st.column_config.NumberColumn("Pedidos Médio", format="%.1f"),
                    "Recência Média (dias)": st.column_config.NumberColumn("Recência (dias)", format="%.0f"),
                },
                use_container_width=True, hide_index=True,
            )
        with col_rfm_bar:
            fig_rfm = go.Figure()
            fig_rfm.add_trace(go.Bar(
                x=df_rfm["segmento"], y=df_rfm["clientes"],
                name="Clientes", marker_color="#89b4fa",
                hovertemplate="<b>%{x}</b><br>Clientes: %{y}<extra></extra>",
            ))
            fig_rfm.add_trace(go.Bar(
                x=df_rfm["segmento"], y=df_rfm["receita"],
                name="Receita (R$)", marker_color="#a6e3a1",
                yaxis="y2",
                hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.2f}<extra></extra>",
            ))
            fig_rfm.update_layout(
                barmode="group",
                paper_bgcolor="#1e1e2e", plot_bgcolor="#1e1e2e",
                font=dict(color="#cdd6f4", size=11),
                yaxis=dict(title="Clientes", gridcolor="#313244"),
                yaxis2=dict(title="Receita", overlaying="y", side="right",
                            tickprefix="R$ ", gridcolor="#313244"),
                legend=dict(orientation="h", yanchor="bottom", y=1.02,
                            xanchor="right", x=1, bgcolor="rgba(0,0,0,0)"),
                height=300, margin=dict(l=10, r=10, t=30, b=80),
                xaxis=dict(tickangle=-20),
            )
            st.plotly_chart(fig_rfm, use_container_width=True)
    else:
        st.info("Dados insuficientes para análise RFM (mínimo 5 clientes).")

    # ── Velocidade de Recompra ─────────────────────────────────────────
    st.markdown('<div class="section-title">Velocidade de Recompra</div>', unsafe_allow_html=True)
    vel = full_cur.get("repurchase_velocity", {})
    vel_prev = full_prev.get("repurchase_velocity", {})
    if vel and vel.get("customers_with_repeat", 0) > 0:
        c1, c2, c3 = st.columns(3)
        with c1:
            metric_card("Clientes com Recompra", vel["customers_with_repeat"],
                        pct(vel["customers_with_repeat"], vel_prev.get("customers_with_repeat")),
                        prefix="", fmt=",d")
        with c2:
            metric_card("Média entre Pedidos", vel["avg_days"],
                        pct(vel["avg_days"], vel_prev.get("avg_days")),
                        prefix="", fmt=".0f", suffix=" dias", inverse=True)
        with c3:
            metric_card("Mediana entre Pedidos", vel["median_days"],
                        pct(vel["median_days"], vel_prev.get("median_days")),
                        prefix="", fmt=".0f", suffix=" dias", inverse=True)
    else:
        st.info("Nenhum cliente com mais de um pedido no período selecionado.")

    # ── 3. GEOGRÁFICO — TODOS OS PEDIDOS ───────────────────────────────
    st.markdown(
        '<div class="section-title">3. Geográfico — Todos os Pedidos Shopify</div>',
        unsafe_allow_html=True,
    )

    # Mapa coroplético do Brasil
    geojson = load_brazil_geojson()
    if geojson and full_cur["geo_states_all"]:
        df_map = pd.DataFrame(full_cur["geo_states_all"])
        fig_map = px.choropleth(
            df_map,
            geojson=geojson,
            locations="state_code",
            featureidkey="properties.sigla",
            color="revenue",
            color_continuous_scale="Blues",
            hover_data={"state": True, "orders": True, "revenue": True, "state_code": False},
            labels={"revenue": "Receita (R$)", "state": "Estado", "orders": "Pedidos"},
        )
        fig_map.update_geos(fitbounds="locations", visible=False)
        fig_map.update_layout(
            paper_bgcolor="#1e1e2e",
            font=dict(color="#cdd6f4"),
            margin=dict(l=0, r=0, t=10, b=0),
            height=420,
            coloraxis_colorbar=dict(title="Receita", tickprefix="R$ ", tickformat=",.0f"),
        )
        st.plotly_chart(fig_map, use_container_width=True)

    states_prev_map = {s["state_code"]: s for s in full_prev["geo_states_all"]}
    states_ya_map = {s["state_code"]: s for s in (full_ya or {}).get("geo_states_all", [])}
    st.markdown('<div class="section-title">Top 20 Estados</div>', unsafe_allow_html=True)
    if full_cur["geo_states_all"]:
        rows = []
        for s in full_cur["geo_states_all"]:
            prev = states_prev_map.get(s["state_code"], {})
            ya = states_ya_map.get(s["state_code"], {})
            row = {
                "Estado": s["state"],
                "UF": s["state_code"],
                "Pedidos": s["orders"],
                "Receita": s["revenue"],
                "Ticket Médio": s["aov"],
                "% do Total": s["pct"],
                "Var%": pct(s["orders"], prev.get("orders")) if prev else None,
            }
            if full_ya:
                row["Var% Ano"] = pct(s["orders"], ya.get("orders")) if ya else None
            rows.append(row)
        col_cfg = {
            "Pedidos": st.column_config.NumberColumn("Pedidos", format="%d"),
            "Receita": st.column_config.NumberColumn("Receita", format="R$ %.2f"),
            "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
            "% do Total": st.column_config.NumberColumn("% do Total", format="%.1f%%"),
            "Var%": st.column_config.NumberColumn("Var%", format="%.1f%%"),
        }
        if full_ya:
            col_cfg["Var% Ano"] = st.column_config.NumberColumn("Var% Ano Ant.", format="%.1f%%")
        st.dataframe(pd.DataFrame(rows), column_config=col_cfg, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum dado geográfico disponível para o período selecionado.")

    cities_prev_map = {(c["city"], c["state_code"]): c for c in full_prev["geo_cities_all"]}
    cities_ya_map = {(c["city"], c["state_code"]): c for c in (full_ya or {}).get("geo_cities_all", [])}
    st.markdown('<div class="section-title">Top 100 Cidades</div>', unsafe_allow_html=True)
    if full_cur["geo_cities_all"]:
        rows = []
        for c in full_cur["geo_cities_all"]:
            prev = cities_prev_map.get((c["city"], c["state_code"]), {})
            ya = cities_ya_map.get((c["city"], c["state_code"]), {})
            row = {
                "Cidade": c["city"],
                "UF": c["state_code"],
                "Pedidos": c["orders"],
                "Receita": c["revenue"],
                "Ticket Médio": c["aov"],
                "% do Total": c["pct"],
                "Var%": pct(c["orders"], prev.get("orders")) if prev else None,
            }
            if full_ya:
                row["Var% Ano"] = pct(c["orders"], ya.get("orders")) if ya else None
            rows.append(row)
        col_cfg = {
            "Pedidos": st.column_config.NumberColumn("Pedidos", format="%d"),
            "Receita": st.column_config.NumberColumn("Receita", format="R$ %.2f"),
            "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
            "% do Total": st.column_config.NumberColumn("% do Total", format="%.1f%%"),
            "Var%": st.column_config.NumberColumn("Var%", format="%.1f%%"),
        }
        if full_ya:
            col_cfg["Var% Ano"] = st.column_config.NumberColumn("Var% Ano Ant.", format="%.1f%%")
        st.dataframe(pd.DataFrame(rows), column_config=col_cfg, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum dado de cidades disponível para o período selecionado.")

    # ── 4. PRODUTOS ────────────────────────────────────────────────────
    st.markdown('<div class="section-title">4. Produtos — Top 50 por Receita</div>', unsafe_allow_html=True)
    prod_prev_map = {p["product"]: p for p in full_prev["products_all"]}
    prod_ya_map = {p["product"]: p for p in (full_ya or {}).get("products_all", [])}
    if full_cur["products_all"]:
        rows = []
        for i, p in enumerate(full_cur["products_all"], 1):
            prev = prod_prev_map.get(p["product"], {})
            ya = prod_ya_map.get(p["product"], {})
            row = {
                "#": i,
                "Produto": p["product"],
                "Quantidade": p["quantity"],
                "Receita": p["revenue"],
                "Ticket Médio": p["aov"],
                "% Receita": p["pct_revenue"],
                "Var%": pct(p["revenue"], prev.get("revenue")) if prev else None,
            }
            if full_ya:
                row["Var% Ano"] = pct(p["revenue"], ya.get("revenue")) if ya else None
            rows.append(row)
        col_cfg = {
            "#": st.column_config.NumberColumn("#", format="%d", width="small"),
            "Quantidade": st.column_config.NumberColumn("Quantidade", format="%d"),
            "Receita": st.column_config.NumberColumn("Receita", format="R$ %.2f"),
            "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
            "% Receita": st.column_config.NumberColumn("% Receita", format="%.1f%%"),
            "Var%": st.column_config.NumberColumn("Var%", format="%.1f%%"),
        }
        if full_ya:
            col_cfg["Var% Ano"] = st.column_config.NumberColumn("Var% Ano Ant.", format="%.1f%%")
        st.dataframe(pd.DataFrame(rows), column_config=col_cfg, use_container_width=True, hide_index=True)
    else:
        st.info("Nenhum dado de produtos disponível para o período selecionado.")

    # ── Cross-sell ─────────────────────────────────────────────────────
    st.markdown('<div class="section-title">Produtos Comprados Juntos (Cross-sell)</div>', unsafe_allow_html=True)
    cross = full_cur.get("cross_sell", [])
    if cross:
        st.dataframe(
            pd.DataFrame(cross).rename(columns={
                "produto_a": "Produto A", "produto_b": "Produto B",
                "pedidos_juntos": "Pedidos Juntos",
            }),
            column_config={"Pedidos Juntos": st.column_config.NumberColumn("Pedidos Juntos", format="%d")},
            use_container_width=True, hide_index=True,
        )
    else:
        st.info("Nenhum pedido com múltiplos produtos no período.")

    # ── 5. PEDIDOS ─────────────────────────────────────────────────────
    st.markdown('<div class="section-title">5. Pedidos</div>', unsafe_allow_html=True)

    c1, c2, c3 = st.columns(3)
    with c1:
        metric_card(
            "Ticket Médio Geral",
            full_cur["avg_ticket"],
            pct(full_cur["avg_ticket"], full_prev["avg_ticket"]),
            delta_ya=pct(full_cur["avg_ticket"], _ya("avg_ticket")),
        )
    with c2:
        metric_card(
            "Ticket Médio — Novos Clientes",
            full_cur["new_ticket"],
            pct(full_cur["new_ticket"], full_prev["new_ticket"]),
            delta_ya=pct(full_cur["new_ticket"], _ya("new_ticket")),
        )
    with c3:
        metric_card(
            "Ticket Médio — Recorrentes",
            full_cur["ret_ticket"],
            pct(full_cur["ret_ticket"], full_prev["ret_ticket"]),
            delta_ya=pct(full_cur["ret_ticket"], _ya("ret_ticket")),
        )

    # ── 6. FINANCEIRO ──────────────────────────────────────────────────
    st.markdown('<div class="section-title">6. Financeiro</div>', unsafe_allow_html=True)

    WEEKDAYS = ["Segunda", "Terça", "Quarta", "Quinta", "Sexta", "Sábado", "Domingo"]

    # Heatmap 7×24
    heatmap_rows = full_cur.get("heatmap", [])
    if heatmap_rows:
        df_hm = pd.DataFrame(heatmap_rows)
        pivot = df_hm.pivot(index="weekday", columns="hour", values="revenue").reindex(WEEKDAYS)
        fig_hm = go.Figure(go.Heatmap(
            z=pivot.values,
            x=[f"{h:02d}h" for h in range(24)],
            y=WEEKDAYS,
            colorscale="Blues",
            hovertemplate="<b>%{y} %{x}</b><br>Receita: R$ %{z:,.2f}<extra></extra>",
            colorbar=dict(title="R$", tickprefix="R$ ", tickformat=",.0f"),
        ))
        fig_hm.update_layout(
            title="Heatmap de Receita — Dia da Semana × Horário (Brasília)",
            paper_bgcolor="#1e1e2e", plot_bgcolor="#1e1e2e",
            font=dict(color="#cdd6f4", size=12),
            xaxis=dict(side="bottom"),
            height=320, margin=dict(l=10, r=10, t=40, b=40),
        )
        st.plotly_chart(fig_hm, use_container_width=True)
    else:
        # Fallback: gráficos separados
        by_weekday = full_cur["by_weekday"]
        fig_wd = go.Figure(go.Bar(
            x=WEEKDAYS, y=[by_weekday.get(d, 0) for d in WEEKDAYS],
            marker_color="#cba6f7",
            hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.2f}<extra></extra>",
        ))
        fig_wd.update_layout(
            title="Receita por Dia da Semana",
            paper_bgcolor="#1e1e2e", plot_bgcolor="#1e1e2e",
            font=dict(color="#cdd6f4"), height=320, margin=dict(l=10, r=10, t=40, b=40),
            yaxis=dict(tickprefix="R$ ", gridcolor="#313244", tickformat=",.0f"),
            xaxis=dict(gridcolor="#313244"),
        )
        st.plotly_chart(fig_wd, use_container_width=True)

        by_hour = full_cur["by_hour"]
        fig_hr = go.Figure(go.Bar(
            x=[f"{h:02d}h" for h in range(24)], y=[by_hour.get(h, 0) for h in range(24)],
            marker_color="#89b4fa",
            hovertemplate="<b>%{x}</b><br>Receita: R$ %{y:,.2f}<extra></extra>",
        ))
        fig_hr.update_layout(
            title="Receita por Horário do Dia (Horário de Brasília)",
            paper_bgcolor="#1e1e2e", plot_bgcolor="#1e1e2e",
            font=dict(color="#cdd6f4"), height=320, margin=dict(l=10, r=10, t=40, b=40),
            yaxis=dict(tickprefix="R$ ", gridcolor="#313244", tickformat=",.0f"),
            xaxis=dict(gridcolor="#313244"),
        )
        st.plotly_chart(fig_hr, use_container_width=True)

    st.markdown('<div class="section-title">Cupons Utilizados</div>', unsafe_allow_html=True)
    coupons = full_cur.get("coupons", [])
    if coupons:
        rows = []
        for cp in coupons:
            rows.append({
                "Cupom": cp["coupon"],
                "Usos": cp["uses"],
                "Desconto Total": cp["total_discount"],
                "Receita Gerada": cp["total_revenue"],
                "Ticket Médio": cp["avg_ticket"],
                "% Receita": cp["pct_revenue"],
            })
        st.dataframe(
            pd.DataFrame(rows),
            column_config={
                "Usos": st.column_config.NumberColumn("Usos", format="%d"),
                "Desconto Total": st.column_config.NumberColumn("Desconto Total", format="R$ %.2f"),
                "Receita Gerada": st.column_config.NumberColumn("Receita Gerada", format="R$ %.2f"),
                "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
                "% Receita": st.column_config.NumberColumn("% Receita", format="%.1f%%"),
            },
            use_container_width=True,
            hide_index=True,
        )
    else:
        st.info("Nenhum cupom utilizado no período selecionado.")


def check_auth():
    if st.session_state.get("authenticated"):
        return True

    st.markdown("""
    <div style="max-width:380px; margin:80px auto 0; text-align:center;">
        <h2 style="color:#cdd6f4; margin-bottom:4px;">📊 Smart GR</h2>
        <p style="color:#a6adc8; margin-bottom:28px;">Performance Dashboard</p>
    </div>
    """, unsafe_allow_html=True)

    col = st.columns([1, 2, 1])[1]
    with col:
        with st.form("login_form"):
            password = st.text_input("Senha", type="password", placeholder="Digite a senha de acesso")
            submitted = st.form_submit_button("Entrar", use_container_width=True)

        if submitted:
            expected = st.secrets.get("PASSWORD", "")
            if password == expected:
                st.session_state.authenticated = True
                st.rerun()
            else:
                st.error("Senha incorreta.")

    return False


def main():
    if not check_auth():
        st.stop()

    # --- Session state ---
    if "last_updated" not in st.session_state:
        st.session_state.last_updated = datetime.now()
    if "claude_analysis" not in st.session_state:
        if os.path.exists(REPORT_FILE):
            with open(REPORT_FILE, encoding="utf-8") as f:
                cached = f.read()
            first_line = cached.split("\n")[0] if cached else ""
            date_str = first_line.split("— Gerado em")[-1].strip() if "— Gerado em" in first_line else None
            st.session_state.claude_analysis = cached
            st.session_state.claude_analysis_date = date_str
        else:
            st.session_state.claude_analysis = None
            st.session_state.claude_analysis_date = None

    # --- Header ---
    col_title, col_btn = st.columns([5, 1])
    with col_title:
        st.markdown("## 📊 Smart GR — Performance Dashboard")
    with col_btn:
        st.markdown("<br>", unsafe_allow_html=True)
        if st.button("🔄 Atualizar dados"):
            st.cache_data.clear()
            st.session_state.last_updated = datetime.now()
            st.rerun()

    # --- Date filter ---
    today = datetime.now(timezone.utc).date()
    col_preset, col_custom = st.columns([2, 4])
    with col_preset:
        preset = st.selectbox("Período de análise", PRESETS, index=5)  # default: Últimos 30 dias

    custom_start = custom_end = None
    if preset == "Período personalizado":
        with col_custom:
            date_range = st.date_input(
                "Selecione o intervalo",
                value=(today - timedelta(days=30), today - timedelta(days=1)),
                max_value=today,
                format="DD/MM/YYYY",
            )
            if isinstance(date_range, (list, tuple)) and len(date_range) == 2:
                custom_start, custom_end = date_range[0], date_range[1]
            elif isinstance(date_range, (list, tuple)) and len(date_range) == 1:
                custom_start = custom_end = date_range[0]
            else:
                custom_start = custom_end = date_range

    cur_start, cur_end, prev_start, prev_end, ya_start, ya_end = compute_date_ranges(
        preset, custom_start, custom_end
    )

    def _fmt_r(s: datetime, e: datetime) -> str:
        sd, ed = s.strftime("%d/%m/%Y"), e.strftime("%d/%m/%Y")
        return sd if sd == ed else f"{sd} – {ed}"

    col_period, col_yago_cb = st.columns([3, 2])
    with col_period:
        st.markdown(
            f"<span style='color:#cdd6f4;font-weight:600;'>{_fmt_r(cur_start, cur_end)}</span>"
            f"<span style='color:#6c7086;'>&nbsp;&nbsp;vs&nbsp;&nbsp;</span>"
            f"<span style='color:#a6adc8;'>{_fmt_r(prev_start, prev_end)}</span>",
            unsafe_allow_html=True,
        )
    with col_yago_cb:
        show_yago = st.checkbox("Comparar com ano anterior", value=False)
        if show_yago:
            st.caption(f"Ano anterior: {_fmt_r(ya_start, ya_end)}")

    # --- Load data ---
    with st.spinner("Carregando dados das APIs…"):
        try:
            shopify_cur, shopify_prev, gads_cur, gads_prev, full_cur, full_prev, abandoned_cur, abandoned_prev = load_data(
                cur_start.isoformat(),
                cur_end.isoformat(),
                prev_start.isoformat(),
                prev_end.isoformat(),
                CACHE_VERSION,
            )
            if show_yago:
                shopify_ya, gads_ya, full_ya = load_yago_data(
                    ya_start.isoformat(), ya_end.isoformat(), CACHE_VERSION
                )
            else:
                shopify_ya = gads_ya = full_ya = None
        except Exception as e:
            st.error(f"Erro ao carregar dados: {e}")
            st.stop()


    # ── Resumo Executivo ──────────────────────────────────────────────
    st.markdown('<div class="big-section" style="border-left-color: #f9e2af;">✨ Resumo Executivo</div>', unsafe_allow_html=True)
    if not ANTHROPIC_API_KEY:
        st.info("Configure ANTHROPIC_API_KEY para gerar o resumo executivo.")
    else:
        facts = build_summary_facts(
            _fmt_r(cur_start, cur_end), shopify_cur, shopify_prev, gads_cur, gads_prev,
            full_cur, full_prev, abandoned_cur,
        )
        try:
            with st.spinner("Escrevendo o resumo executivo…"):
                summary = generate_executive_summary(facts)
        except anthropic.APIError as e:
            summary = None
            st.caption(f"Não foi possível gerar o resumo agora ({type(e).__name__}).")
        if summary:
            st.markdown(summary)
            st.caption("Gerado pelo Claude a partir dos números deste relatório.")

    render_funnels(full_cur, abandoned_cur, gads_cur)

    # ── Google Ads — Performance de Mídia ────────────────────────────
    st.markdown('<div class="big-section">📣 Google Ads — Performance de Mídia</div>', unsafe_allow_html=True)

    # --- KPI Cards ---
    st.markdown('<div class="section-title">Métricas Principais — Google Ads (Dados da Plataforma)</div>', unsafe_allow_html=True)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        metric_card(
            "Receita Atribuída (GA)",
            gads_cur["revenue"],
            pct(gads_cur["revenue"], gads_prev["revenue"]),
            delta_ya=pct(gads_cur["revenue"], gads_ya["revenue"]) if gads_ya else None,
        )
    with c2:
        metric_card(
            "ROAS (GA)",
            gads_cur["roas"],
            pct(gads_cur["roas"], gads_prev["roas"]),
            prefix="", fmt=".2f",
            delta_ya=pct(gads_cur["roas"], gads_ya["roas"]) if gads_ya else None,
        )
    with c3:
        metric_card(
            "Conversões (GA)",
            gads_cur["conversions"],
            pct(gads_cur["conversions"], gads_prev["conversions"]),
            prefix="", fmt=".1f",
            delta_ya=pct(gads_cur["conversions"], gads_ya["conversions"]) if gads_ya else None,
        )
    with c4:
        metric_card(
            "CPA",
            gads_cur["cpa"],
            pct(gads_cur["cpa"], gads_prev["cpa"]),
            inverse=True,
            delta_ya=pct(gads_cur["cpa"], gads_ya["cpa"]) if gads_ya else None,
        )

    # --- KPIs secundários ---
    st.markdown('<div class="section-title">Google Ads — Métricas de Mídia</div>', unsafe_allow_html=True)
    c1, c2, c3, c4, c5 = st.columns(5)
    with c1:
        metric_card("Gasto Total", gads_cur["cost"], pct(gads_cur["cost"], gads_prev["cost"]),
                    delta_ya=pct(gads_cur["cost"], gads_ya["cost"]) if gads_ya else None)
    with c2:
        metric_card("Cliques", gads_cur["clicks"], pct(gads_cur["clicks"], gads_prev["clicks"]),
                    prefix="", fmt=",d",
                    delta_ya=pct(gads_cur["clicks"], gads_ya["clicks"]) if gads_ya else None)
    with c3:
        metric_card("CTR", gads_cur["ctr"], pct(gads_cur["ctr"], gads_prev["ctr"]),
                    prefix="", fmt=".2f",
                    delta_ya=pct(gads_cur["ctr"], gads_ya["ctr"]) if gads_ya else None)
    with c4:
        metric_card("CPC Médio", gads_cur["cpc"], pct(gads_cur["cpc"], gads_prev["cpc"]),
                    inverse=True,
                    delta_ya=pct(gads_cur["cpc"], gads_ya["cpc"]) if gads_ya else None)
    with c5:
        metric_card("CPA", gads_cur["cpa"], pct(gads_cur["cpa"], gads_prev["cpa"]),
                    inverse=True,
                    delta_ya=pct(gads_cur["cpa"], gads_ya["cpa"]) if gads_ya else None)

    # --- Histórico mensal Google Ads ---
    st.markdown('<div class="section-title">Histórico Mensal Google Ads — ROAS, Conversão e Custo</div>', unsafe_allow_html=True)
    monthly_data = load_monthly_gads()
    if monthly_data:
        st.plotly_chart(monthly_gads_chart(monthly_data), use_container_width=True)
    else:
        st.info("Dados históricos mensais não disponíveis.")

    # --- Gráfico por campanha ---
    st.markdown('<div class="section-title">Gasto vs Receita por Campanha</div>', unsafe_allow_html=True)
    st.plotly_chart(campaign_chart(gads_cur, gads_prev), use_container_width=True)

    # --- Tabela de campanhas ---
    st.markdown('<div class="section-title">Campanhas Ativas — Detalhamento</div>', unsafe_allow_html=True)
    prev_camp_map = {c["name"]: c for c in gads_prev["campaigns"]}
    active = sorted([c for c in gads_cur["campaigns"] if c["cost"] > 0], key=lambda c: c["roas"], reverse=True)
    camp_rows = []
    for c in active:
        prev = prev_camp_map.get(c["name"], {})
        roas_var = pct(c["roas"], prev.get("roas", 0))
        camp_rows.append({
            "Campanha": c["name"],
            "Gasto (R$)": c["cost"],
            "Receita (R$)": c["revenue"],
            "ROAS": c["roas"],
            "Var. ROAS": roas_var,
            "Conversões": c["conversions"],
            "CPA (R$)": c["cpa"] if c["conversions"] > 0 else None,
            "CTR (%)": c["ctr"],
        })

    df_camps = pd.DataFrame(camp_rows)
    df_camps["Var. ROAS"] = df_camps["Var. ROAS"].apply(
        lambda v: f"+{v:.1f}%" if v and v >= 0 else (f"{v:.1f}%" if v else "—")
    )
    st.dataframe(
        df_camps,
        column_config={
            "Gasto (R$)": st.column_config.NumberColumn("Gasto (R$)", format="R$ %.2f"),
            "Receita (R$)": st.column_config.NumberColumn("Receita (R$)", format="R$ %.2f"),
            "ROAS": st.column_config.NumberColumn("ROAS", format="%.2fx"),
            "Conversões": st.column_config.NumberColumn("Conversões", format="%.1f"),
            "CPA (R$)": st.column_config.NumberColumn("CPA (R$)", format="R$ %.2f"),
            "CTR (%)": st.column_config.NumberColumn("CTR (%)", format="%.2f%%"),
        },
        use_container_width=True,
        hide_index=True,
    )

    # --- Produtos que gastam sem vender ---
    st.markdown('<div class="section-title">🔍 Produtos que Gastam sem Vender — Performance Max</div>', unsafe_allow_html=True)
    pw = gads_cur.get("product_waste")
    if not pw or not pw["product_count"]:
        st.info("Sem dados de desempenho por produto no período.")
    else:
        pw_prev = gads_prev.get("product_waste") or {}
        c1, c2, c3 = st.columns(3)
        with c1:
            metric_card("Verba sem Retorno", pw["wasted_cost"],
                        pct(pw["wasted_cost"], pw_prev.get("wasted_cost")), inverse=True)
        with c2:
            metric_card("% da Verba sem Retorno", pw["wasted_pct"],
                        pct(pw["wasted_pct"], pw_prev.get("wasted_pct")),
                        prefix="", fmt=".1f", suffix="%", inverse=True)
        with c3:
            metric_card("Produtos sem Venda", pw["wasted_count"],
                        pct(pw["wasted_count"], pw_prev.get("wasted_count")),
                        prefix="", fmt=",d", suffix=f" de {pw['product_count']}", inverse=True)
        st.caption(
            "Produtos com gasto e nenhuma conversão no período. São candidatos a sair dos grupos de "
            "recursos ou a ter preço, imagem e página revisados."
        )
        tab_waste, tab_win = st.tabs(["🔻 Gastando sem vender", "🏆 Produtos que mais vendem"])
        with tab_waste:
            df_w = pd.DataFrame(pw["wasted"][:50])[["product", "cost", "clicks"]]
            st.dataframe(
                df_w.rename(columns={"product": "Produto", "cost": "Gasto (R$)", "clicks": "Cliques"}),
                column_config={
                    "Gasto (R$)": st.column_config.NumberColumn("Gasto (R$)", format="R$ %.2f"),
                    "Cliques": st.column_config.NumberColumn("Cliques", format="%d"),
                },
                use_container_width=True, hide_index=True,
            )
        with tab_win:
            if pw["winners"]:
                df_win = pd.DataFrame(pw["winners"])[["product", "cost", "revenue", "roas", "conversions"]]
                st.dataframe(
                    df_win.rename(columns={"product": "Produto", "cost": "Gasto (R$)", "revenue": "Receita (R$)",
                                           "roas": "ROAS", "conversions": "Conversões"}),
                    column_config={
                        "Gasto (R$)": st.column_config.NumberColumn("Gasto (R$)", format="R$ %.2f"),
                        "Receita (R$)": st.column_config.NumberColumn("Receita (R$)", format="R$ %.2f"),
                        "ROAS": st.column_config.NumberColumn("ROAS", format="%.2fx"),
                        "Conversões": st.column_config.NumberColumn("Conversões", format="%.1f"),
                    },
                    use_container_width=True, hide_index=True,
                )

    # ── Carrinhos Abandonados ─────────────────────────────────────────
    st.markdown('<div class="section-title">🛒 Carrinhos Abandonados</div>', unsafe_allow_html=True)

    def _render_abandoned(ab, ab_prev, title):
        if ab is None:
            st.warning("Não foi possível carregar dados de carrinhos abandonados.")
            return
        if ab["count"] == 0:
            st.info(f"Nenhum carrinho abandonado encontrado no período — {title}.")
            return

        ab_p = ab_prev or {}
        c1, c2, c3, c4 = st.columns(4)
        with c1:
            metric_card("Carrinhos Abandonados", ab["count"],
                        pct(ab["count"], ab_p.get("count")),
                        prefix="", fmt=",d", inverse=True)
        with c2:
            metric_card("Receita Potencial Perdida", ab["potential_revenue"],
                        pct(ab["potential_revenue"], ab_p.get("potential_revenue")),
                        inverse=True)
        with c3:
            metric_card("Ticket Médio Abandonado", ab["avg_cart_value"],
                        pct(ab["avg_cart_value"], ab_p.get("avg_cart_value")))
        with c4:
            metric_card("Taxa de Abandono", ab["abandonment_rate"],
                        pct(ab["abandonment_rate"], ab_p.get("abandonment_rate")),
                        prefix="", fmt=".1f", suffix="%", inverse=True)

        funnel = ab.get("funnel")
        if funnel:
            st.markdown(f"**Em que etapa o cliente abandonou — {title}**")
            df_funnel = pd.DataFrame([
                {"Etapa": v["label"], "Carrinhos": v["count"], "Receita Potencial (R$)": v["potential_revenue"]}
                for v in funnel.values()
            ])
            st.dataframe(
                df_funnel,
                column_config={
                    "Carrinhos": st.column_config.NumberColumn("Carrinhos", format="%d"),
                    "Receita Potencial (R$)": st.column_config.NumberColumn("Receita Potencial (R$)", format="R$ %.2f"),
                },
                use_container_width=True, hide_index=True,
            )
            st.caption("Quanto mais avançada a etapa (frete/pagamento), mais perto o cliente estava de finalizar a compra.")

        if ab.get("customers"):
            with st.expander(f"📋 Top {len(ab['customers'])} Clientes para Recuperação — {title}"):
                df_cust = pd.DataFrame(ab["customers"])
                df_cust["last_abandoned_at"] = pd.to_datetime(df_cust["last_abandoned_at"]).dt.strftime("%d/%m/%Y %H:%M")
                st.dataframe(
                    df_cust.rename(columns={
                        "name": "Nome",
                        "email": "E-mail",
                        "phone": "Telefone",
                        "count": "Carrinhos Abandonados",
                        "potential_revenue": "Valor Potencial (R$)",
                        "last_abandoned_at": "Última Tentativa",
                        "checkout_url": "Link de Recuperação",
                    }),
                    column_config={
                        "Carrinhos Abandonados": st.column_config.NumberColumn("Carrinhos Abandonados", format="%d"),
                        "Valor Potencial (R$)": st.column_config.NumberColumn("Valor Potencial (R$)", format="R$ %.2f"),
                        "Link de Recuperação": st.column_config.LinkColumn("Link de Recuperação", display_text="Abrir"),
                    },
                    use_container_width=True, hide_index=True,
                )
                st.download_button(
                    "⬇️ Baixar lista (CSV)",
                    data=df_cust.to_csv(index=False).encode("utf-8-sig"),
                    file_name=f"clientes_carrinho_abandonado_{title.lower().replace(' ', '_')}.csv",
                    mime="text/csv",
                    key=f"download_abandoned_{title}",
                )

        if ab["top_products"]:
            st.markdown(f"**Top Produtos nos Carrinhos Abandonados — {title}**")
            df_ab = pd.DataFrame(ab["top_products"])
            st.dataframe(
                df_ab.rename(columns={
                    "product": "Produto",
                    "quantity": "Qtd Abandonada",
                    "potential_revenue": "Receita Potencial (R$)",
                }),
                column_config={
                    "Qtd Abandonada": st.column_config.NumberColumn("Qtd Abandonada", format="%d"),
                    "Receita Potencial (R$)": st.column_config.NumberColumn("Receita Potencial (R$)", format="R$ %.2f"),
                },
                use_container_width=True, hide_index=True,
            )

    tab_all, tab_gads = st.tabs(["🌐 Todos os Canais", "🎯 Google Ads"])
    with tab_all:
        _render_abandoned(
            abandoned_cur.get("all"), abandoned_prev.get("all"),
            "Todos os Canais",
        )
    with tab_gads:
        _render_abandoned(
            abandoned_cur.get("google"), abandoned_prev.get("google"),
            "Google Ads",
        )

    # --- Top 20 produtos ---
    st.markdown('<div class="section-title">Top 20 Produtos — Google Ads (Período Atual)</div>', unsafe_allow_html=True)
    df_prod = products_dataframe(shopify_cur, shopify_prev)
    df_prod = df_prod.sort_values("Receita", ascending=False).reset_index(drop=True)
    df_prod["#"] = range(1, len(df_prod) + 1)
    df_prod["Var. Qtd"] = df_prod["Var. Qtd"].apply(
        lambda v: f"+{v:.1f}%" if v is not None and v >= 0 else (f"{v:.1f}%" if v is not None else "—")
    )
    st.dataframe(
        df_prod,
        column_config={
            "#": st.column_config.NumberColumn("#", format="%d", width="small"),
            "Qtd": st.column_config.NumberColumn("Qtd", format="%d"),
            "Receita": st.column_config.NumberColumn("Receita", format="R$ %.2f"),
            "Ticket Médio": st.column_config.NumberColumn("Ticket Médio", format="R$ %.2f"),
        },
        use_container_width=True,
        hide_index=True,
    )

    # --- Dados Geográficos ---
    render_geo_tables(shopify_cur, shopify_prev, shopify_ya=shopify_ya)

    # ── Shopify — Visão Completa ──────────────────────────────────────
    render_shopify_full_section(full_cur, full_prev, full_ya=full_ya,
                                preset=preset, cur_start=cur_start, cur_end=cur_end)

    # --- Análise Claude ---
    st.markdown('<div class="section-title">Análise e Recomendações — Claude AI</div>', unsafe_allow_html=True)

    col_report, col_gen = st.columns([4, 1])
    with col_gen:
        generate = st.button("🤖 Gerar nova análise")

    if generate:
        if not ANTHROPIC_API_KEY:
            st.error("ANTHROPIC_API_KEY não encontrada no .env")
        else:
            with st.spinner("Claude está processando a análise… isso pode levar alguns segundos."):
                content, date_str = generate_claude_analysis(
                    shopify_cur, shopify_prev, gads_cur, gads_prev
                )
            st.session_state.claude_analysis = content
            st.session_state.claude_analysis_date = date_str
            st.success("Análise gerada e salva!")

    if st.session_state.get("claude_analysis_date"):
        st.caption(f"Última análise gerada em: {st.session_state.claude_analysis_date}")

    if st.session_state.get("claude_analysis"):
        with st.expander("Ver relatório completo", expanded=True):
            st.markdown(st.session_state.claude_analysis)
    else:
        st.info("Nenhum relatório gerado ainda. Clique em '🤖 Gerar nova análise'.")

    # --- Footer ---
    last = st.session_state.last_updated.strftime("%d/%m/%Y às %H:%M:%S")
    st.markdown(
        f'<div class="footer">Última atualização: {last} · Smart GR Performance Dashboard</div>',
        unsafe_allow_html=True,
    )


if __name__ == "__main__":
    main()
