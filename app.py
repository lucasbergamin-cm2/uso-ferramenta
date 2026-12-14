"""Painel de uso da ferramenta: SQL Server -> pipeline_uso.py -> Google Sheets "Base de uso - Mobato" -> Streamlit."""
import html
import json
from pathlib import Path

import gspread
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from matplotlib.colors import LinearSegmentedColormap

import relatorio_uso

st.set_page_config(page_title="Uso da ferramenta", page_icon="📊", layout="wide")

# =============================================================================
# PALETA E CONSTANTES
# =============================================================================
AZUL, CIANO, CINZA, LIMA, LIMA_CLARO = "#078CA9", "#53D1EC", "#F2F2F2", "#C5DF16", "#DDF156"
AZUL_ESCURO, LIMA_ESCURO = "#056A80", "#8FA30E"
TINTA, TINTA_SUAVE, ALERTA = "#1E2A32", "#5B6B75", "#C0392B"
FUSO = "America/Sao_Paulo"
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]

# Marcas homologadas: só elas entram na aderência. Chave = marca como está no cadastro (maiúsculas).
# Stellantis sem RAM e Chrysler.
MONTADORA_HOMOLOGADA = {
    "HYUNDAI": "Hyundai", "TOYOTA": "Toyota",
    "FIAT": "Stellantis", "JEEP": "Stellantis", "PEUGEOT": "Stellantis", "CITROEN": "Stellantis",
    "CITROEN & PEUGEOT": "Stellantis", "LEAPMOTOR": "Stellantis",
    "RENAULT": "Renault",
    "JAGUAR": "JLR", "LAND ROVER": "JLR", "JAGUAR & LAND ROVER": "JLR",
    "NISSAN": "Nissan",
    "CHEVROLET": "GM", "CADILLAC": "GM",
}
NAO_HOMOLOGADA = "Não homologada"
# Revendas só de consulta de números (BI), não são lojas oficiais: nome terminando em "- BI"
PADRAO_REVENDA_BI = r"[-–]\s*BI\s*$"
MAPA_CORES = LinearSegmentedColormap.from_list("mobato", ["#F4F7F9", "#078CA9"])  # heatmap: branco até o azul
REGIAO_POR_UF = {
    **dict.fromkeys(["AC", "AP", "AM", "PA", "RO", "RR", "TO"], "Norte"),
    **dict.fromkeys(["AL", "BA", "CE", "MA", "PB", "PE", "PI", "RN", "SE"], "Nordeste"),
    **dict.fromkeys(["DF", "GO", "MS", "MT"], "Centro-Oeste"),
    **dict.fromkeys(["ES", "MG", "RJ", "SP"], "Sudeste"),
    **dict.fromkeys(["PR", "RS", "SC"], "Sul"),
}
META_ADERENCIA = 0.5      # aderência abaixo disso entra no alerta
QUEDA_FORTE = 0.3         # queda de volume a partir disso (mês completo contra o anterior)
VOLUME_MIN_QUEDA = 20     # só avalia queda de quem tinha pelo menos esse volume no mês anterior
DIAS_INATIVA = 20         # revenda ativa sem atendimento há esse número de dias
COLS_COMP = ["QTD_OC", "QTD_OC_APROVADO", "QTD_OC_REPROVADO", "QTD_OC_PENDENTE", "PECA_GERADO", "PECA_APROVADO",
             "PECA_REPROVADO", "PECA_PENDENTE", "SERVICO_GERADO", "SERVICO_APROVADO", "SERVICO_REPROVADO",
             "SERVICO_PENDENTE"]


def agora() -> pd.Timestamp:
    """Data e hora de Brasília, sem fuso (o Streamlit Cloud roda em UTC)."""
    return pd.Timestamp.now(tz=FUSO).tz_localize(None)


SOMBRA = "0 1px 2px rgba(5,60,75,.06), 0 6px 18px rgba(5,60,75,.10)"
CSS = f"""
<style>
.block-container {{ padding-top: 1.4rem; padding-bottom: 3rem; max-width: 1480px; }}
section[data-testid="stSidebar"] {{ background: #fff; box-shadow: 2px 0 14px rgba(5,60,75,.08); }}
[data-testid="stSidebarHeader"] img, [data-testid="stLogo"] {{ height: 2.6rem; max-width: 100%; }}

.hdr {{ background: {AZUL}; border-radius: 14px; padding: 20px 26px; display: flex; gap: 16px;
        justify-content: space-between; align-items: center; flex-wrap: wrap;
        box-shadow: 0 8px 24px rgba(7,140,169,.30); margin-bottom: 14px;
        border-bottom: 5px solid {LIMA}; }}
.hdr h1 {{ color: #fff; font-size: 30px; font-weight: 700; margin: 0; padding: 0; line-height: 1.15; }}
.hdr p {{ color: rgba(255,255,255,.88); margin: 4px 0 0; font-size: 14px; }}
.hdr .lido {{ background: rgba(255,255,255,.16); color: #fff; font-size: 13px; padding: 6px 12px;
              border-radius: 8px; white-space: nowrap; }}

.kpis {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(148px, 1fr)); gap: 16px; margin: 4px 0 18px; }}
.kpi {{ background: #fff; border-radius: 12px; padding: 14px 18px 14px; box-shadow: {SOMBRA};
        border-left: 5px solid var(--c); }}
.kpi-t {{ font-size: 13px; color: {TINTA_SUAVE}; font-weight: 600; line-height: 1.3; }}
.kpi-v {{ font-size: 30px; font-weight: 700; color: {TINTA}; line-height: 1.15; margin-top: 6px;
          font-variant-numeric: tabular-nums; }}
.kpi-d {{ font-size: 12.5px; margin-top: 4px; color: {TINTA_SUAVE}; }}
.kpi-d.bom {{ color: {AZUL_ESCURO}; font-weight: 600; }}
.kpi-d.ruim {{ color: {ALERTA}; font-weight: 600; }}

div[class*="st-key-card_"] {{ background: #fff; border-radius: 12px; padding: 16px 18px 10px; box-shadow: {SOMBRA}; }}
.card-t {{ font-weight: 700; font-size: 16px; color: {TINTA}; line-height: 1.3; }}
.card-s {{ font-size: 12.5px; color: {TINTA_SUAVE}; margin-top: 2px; }}

/* abas: seletores por role valem para o Streamlit antigo (BaseWeb) e o novo (react-aria) */
.stTabs [role="tablist"] {{ gap: 4px; background: #fff; padding: 6px; border-radius: 12px; border: 0;
                            box-shadow: {SOMBRA}; margin-bottom: 14px; flex-wrap: wrap; }}
.stTabs [role="tab"] {{ height: 38px; padding: 0 16px; border-radius: 8px; display: flex; align-items: center; }}
.stTabs [role="tab"]:hover {{ background: #E8F4F7; }}
.stTabs [role="tab"][aria-selected="true"] {{ background: {AZUL}; }}
.stTabs [role="tab"][aria-selected="true"] p {{ color: #fff; font-weight: 600; }}
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"],
.stTabs .react-aria-SelectionIndicator {{ display: none; }}

.hm-wrap {{ overflow-x: auto; }}
.hm {{ width: 100%; border-collapse: separate; border-spacing: 0; font-size: 13.5px; color: {TINTA}; margin: 0; }}
.hm, .hm * {{ border: 0 !important; }}
.hm tr {{ background: transparent !important; }}
.hm th {{ text-align: right; font-weight: 600; color: {TINTA_SUAVE}; padding: 6px 10px; white-space: nowrap; }}
.hm th:first-child, .hm td.rot {{ text-align: left; }}
.hm td {{ padding: 7px 10px; }}
.hm td.n {{ text-align: right; font-variant-numeric: tabular-nums; min-width: 64px; box-shadow: inset 0 0 0 2px #fff; }}
.hm tbody td.rot {{ box-shadow: inset 0 -1px 0 {CINZA}; }}
.hm tfoot td {{ font-weight: 700; box-shadow: inset 0 2px 0 #D5DEE2 !important; }}

.cal-wrap {{ overflow-x: auto; }}
.cal {{ display: grid; grid-template-columns: repeat(7, minmax(110px, 1fr)); gap: 5px; min-width: 780px; }}
.cal-h {{ font-size: 12px; font-weight: 600; color: {TINTA_SUAVE}; text-align: center; padding: 2px 0 4px; }}
.cal-d {{ background: #fff; border: 1px solid #E3E9ED; border-radius: 8px; min-height: 96px; padding: 4px 5px 6px; }}
.cal-d.vazio {{ background: transparent; border: 0; }}
.cal-d.hoje {{ border: 2px solid {AZUL}; }}
.cal-d.fds {{ background: #F7F9FA; }}
.cal-n {{ font-size: 12px; font-weight: 600; color: {TINTA_SUAVE}; }}
.cal-d.hoje .cal-n {{ color: {AZUL}; }}
.chip {{ display: block; font-size: 11.5px; line-height: 1.35; padding: 2px 6px; margin-top: 3px; border-radius: 5px;
         white-space: nowrap; overflow: hidden; text-overflow: ellipsis; text-decoration: none !important; }}
.chip.atrasada {{ background: #FADBD8; color: {ALERTA} !important; }}
.chip.andamento {{ background: #D6EEF3; color: {AZUL_ESCURO} !important; }}
.chip.proxima {{ background: #EEF6C6; color: #4E5C07 !important; }}
.chip.agendada {{ background: #EEF1F3; color: {TINTA} !important; }}
.chip-mais {{ font-size: 11px; color: {TINTA_SUAVE}; margin-top: 3px; }}
.cal-leg {{ display: flex; gap: 14px; flex-wrap: wrap; font-size: 12.5px; color: {TINTA_SUAVE}; margin: 4px 0 10px; }}
.cal-leg span::before {{ content: ""; display: inline-block; width: 10px; height: 10px; border-radius: 3px;
                         margin-right: 5px; vertical-align: -1px; background: var(--c); }}

.login {{ max-width: 460px; margin: 8vh auto 0; background: #fff; border-radius: 14px; padding: 28px;
          box-shadow: {SOMBRA}; border-top: 5px solid {AZUL}; }}
.login h1 {{ font-size: 26px; margin: 0 0 6px; padding: 0; color: {TINTA}; }}
.login p {{ color: {TINTA_SUAVE}; margin: 0; }}
/* Seta do expander: o Streamlit desenha com a fonte de ícones; se ela não carrega, aparece o texto
   "keyboard_arrow_right" por cima do título. Troca por uma seta desenhada em CSS. */
[data-testid="stExpander"] summary [data-testid="stIconMaterial"] {{ font-size: 0 !important; width: 1.1rem;
    display: inline-flex; justify-content: center; overflow: hidden; }}
[data-testid="stExpander"] summary [data-testid="stIconMaterial"]::before {{ content: ""; width: 7px; height: 7px;
    border-right: 2px solid currentColor; border-bottom: 2px solid currentColor; transform: rotate(-45deg);
    transition: transform .15s; }}
[data-testid="stExpander"] details[open] > summary [data-testid="stIconMaterial"]::before {{ transform: rotate(45deg); }}
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

# Logo no topo da barra lateral (também aparece na tela de login). Se o arquivo não existir, segue sem logo.
LOGO = Path(__file__).parent / "assets" / "logo_mobato.png"
MAPA_UF = Path(__file__).parent / "assets" / "br_uf.geojson"  # contorno dos estados (simplificado, ~130 KB)


@st.cache_data
def geo_uf() -> dict | None:
    return json.loads(MAPA_UF.read_text(encoding="utf-8")) if MAPA_UF.exists() else None
if LOGO.exists():
    st.logo(str(LOGO), size="large")


def para_data(s: pd.Series) -> pd.Series:
    """Converte serial do Sheets (dias desde 1899-12-30) ou texto dd/mm/aaaa em datetime."""
    num = pd.to_numeric(s, errors="coerce")
    serial = pd.to_datetime(num, unit="D", origin="1899-12-30")
    texto = pd.to_datetime(s.where(num.isna()), format="%d/%m/%Y", errors="coerce")
    return serial.fillna(texto)


# =============================================================================
# ACESSO
# =============================================================================
def exigir_acesso() -> None:
    """Login Google + lista de e-mails em secrets ([acessos])."""
    if not st.user.is_logged_in:
        st.markdown("<div class='login'><h1>Uso da ferramenta</h1>"
                    "<p>Entre com a sua conta Google da empresa para ver o painel.</p></div>",
                    unsafe_allow_html=True)
        _, meio, _ = st.columns([1, 1, 1])
        meio.button("Entrar com Google", on_click=st.login, type="primary", use_container_width=True)
        st.stop()
    acessos = {str(k).lower() for k in st.secrets["acessos"].keys()}
    if str(st.user.email).lower() not in acessos:
        st.error(f"{st.user.email} não tem acesso a este painel. Peça liberação ao time de dados.")
        st.button("Sair", on_click=st.logout)
        st.stop()


# =============================================================================
# DADOS
# =============================================================================
ABAS = ["revendas", "uso_mensal", "passagens_mensal", "complementar_mensal", "entrega_impecavel_mensal",
        "meses", "modulos"]


@st.cache_data(ttl=1800, show_spinner="Lendo a base de uso…")
def carregar() -> dict:
    gc = gspread.service_account_from_dict(dict(st.secrets["gcp_service_account"]))
    planilha = gc.open_by_key(st.secrets["sheets"]["id"])
    dados = {}
    for nome in ABAS:
        try:
            dados[nome] = pd.DataFrame(planilha.worksheet(nome).get_all_records(value_render_option="UNFORMATTED_VALUE"))
        except gspread.exceptions.WorksheetNotFound:
            dados[nome] = pd.DataFrame()
    if len(dados["revendas"]) < 100 or dados["uso_mensal"].empty:
        raise RuntimeError("a planilha veio incompleta; provavelmente está sendo atualizada.")
    return preparar(dados) | {"lido_em": agora()}


def preparar(d: dict) -> dict:
    rev = d["revendas"].copy()
    rev["CHAVE"] = rev["CHAVE"].astype(str)
    for c in ["NOME_FANTASIA", "MARCA", "CIDADE", "UF", "REGIONAL", "GESTOR", "ATIVA", "RAZAO_SOCIAL", "CNPJ"]:
        rev[c] = rev.get(c, "").fillna("").astype(str).str.strip()
    rev["MARCA"] = rev["MARCA"].str.upper()
    rev["MONTADORA"] = rev["MARCA"].map(MONTADORA_HOMOLOGADA).fillna(NAO_HOMOLOGADA)
    rev["HOMOLOGADA"] = rev["MONTADORA"] != NAO_HOMOLOGADA
    for c in ["DATA_PRIMEIRO_ATENDIMENTO", "DATA_ULTIMO_ATENDIMENTO"]:
        rev[c] = para_data(rev[c].replace("", np.nan))
    rev["DIAS_SEM_USO"] = (agora().normalize() - rev["DATA_ULTIMO_ATENDIMENTO"]).dt.days
    rev["REVENDA"] = rev["NOME_FANTASIA"].where(rev["NOME_FANTASIA"] != "", rev["RAZAO_SOCIAL"])
    # NOME_GRUPO vem do pipeline novo; enquanto a planilha não for recarregada, usa o id do grupo
    id_grupo = rev.get("ID_GRUPO", pd.Series("", index=rev.index)).astype(str)
    rev["GRUPO"] = rev.get("NOME_GRUPO", pd.Series("", index=rev.index)).fillna("").astype(str).str.strip()
    rev["GRUPO"] = rev["GRUPO"].where(rev["GRUPO"] != "", "Grupo " + id_grupo)
    rev["REGIAO"] = rev["UF"].map(REGIAO_POR_UF).fillna("Sem UF")

    # Fora do painel inteiro: revendas de BI (nome termina em "- BI"), que existem só para consulta de números
    e_bi = (rev["REVENDA"].str.contains(PADRAO_REVENDA_BI, case=False, regex=True)
            | rev["NOME_FANTASIA"].str.contains(PADRAO_REVENDA_BI, case=False, regex=True))
    chaves_bi = set(rev.loc[e_bi, "CHAVE"])
    rev = rev[~e_bi].copy()
    for nome in ["uso_mensal", "passagens_mensal", "complementar_mensal", "entrega_impecavel_mensal"]:
        if not d[nome].empty:
            d[nome] = d[nome][~d[nome]["CHAVE"].astype(str).isin(chaves_bi)].copy()

    for nome in ["uso_mensal", "passagens_mensal", "complementar_mensal", "entrega_impecavel_mensal"]:
        df = d[nome]
        if not df.empty:
            df["CHAVE"], df["MES"] = df["CHAVE"].astype(str), df["MES"].astype(str)
            for c in df.columns:
                if c not in ("CHAVE", "MES", "MODULO", "CATEGORIA"):
                    df[c] = pd.to_numeric(df[c], errors="coerce").fillna(0)

    mods = d["modulos"].sort_values("ORDEM") if not d["modulos"].empty else pd.DataFrame(
        {"MODULO": [], "CONTA_ADERENCIA": []})
    modulos_aderencia = mods.loc[mods["CONTA_ADERENCIA"] == "Sim", "MODULO"].tolist()
    meses = d["meses"].copy()
    meses["MES"] = meses["MES"].astype(str)
    meses = meses.sort_values("MES")
    parciais = set(meses.loc[meses["COMPLETO"] != "Sim", "MES"])

    # Grade revenda × mês (zeros onde não houve uso) com volume, amplitude e passagens
    uso = d["uso_mensal"]
    ader = uso[uso["MODULO"].isin(modulos_aderencia)]
    grade = pd.MultiIndex.from_product([rev["CHAVE"], meses["MES"]], names=["CHAVE", "MES"]).to_frame(index=False)
    vol5 = ader.groupby(["CHAVE", "MES"])["QTD"].sum().rename("VOLUME_5MOD")
    amp = ader[ader["QTD"] > 0].groupby(["CHAVE", "MES"])["MODULO"].nunique().rename("AMPLITUDE")
    vol_total = uso.groupby(["CHAVE", "MES"])["QTD"].sum().rename("VOLUME_TOTAL")
    rm = grade.join(vol5, on=["CHAVE", "MES"]).join(amp, on=["CHAVE", "MES"]).join(vol_total, on=["CHAVE", "MES"])
    pas = d["passagens_mensal"]
    if not pas.empty:
        rm = rm.merge(pas[["CHAVE", "MES", "PASSAGENS", "OS_DMS", "OS_MOBATO"]], on=["CHAVE", "MES"], how="left")
        # Para a aderência, cada módulo conta no máximo uma vez por passagem: min(registros do módulo, passagens).
        # Assim a aderência nunca passa de 100%, mesmo com checklist repetido ou passagem faltando no DMS.
        lim = ader.merge(pas[["CHAVE", "MES", "PASSAGENS"]], on=["CHAVE", "MES"], how="left")
        lim["QTD_LIM"] = np.minimum(lim["QTD"], pd.to_numeric(lim["PASSAGENS"], errors="coerce").fillna(0))
        rm = rm.join(lim.groupby(["CHAVE", "MES"])["QTD_LIM"].sum().rename("VOL_ADER"), on=["CHAVE", "MES"])
    for c in ["VOLUME_5MOD", "VOL_ADER", "AMPLITUDE", "VOLUME_TOTAL", "PASSAGENS", "OS_DMS", "OS_MOBATO"]:
        rm[c] = rm.get(c, 0)
        rm[c] = pd.to_numeric(rm[c], errors="coerce").fillna(0)
    return {"rev": rev, "rm": rm, "uso": uso, "comp": d["complementar_mensal"], "ent": d["entrega_impecavel_mensal"],
            "meses": meses, "parciais": parciais, "mod_ader": modulos_aderencia,
            "ordem_mod": mods["MODULO"].tolist(), "n_bi": len(chaves_bi)}


# =============================================================================
# CÁLCULOS
# =============================================================================
def rotulo(mes: str, parciais: set) -> str:
    return rotulo_mes(pd.Timestamp(f"{mes}-01")) + ("*" if mes in parciais else "")


def reais(v: float) -> str:
    """R$ compacto: R$ 10,4 bi / R$ 178,2 mi / R$ 54 mil."""
    if pd.isna(v):
        return "—"
    for lim, suf in ((1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if abs(v) >= lim:
            return f"R$ {v / lim:,.1f} {suf}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {v:,.0f}".replace(",", ".")


def legenda_direita(fig: go.Figure) -> go.Figure:
    """Legenda vertical à direita: nomes longos não se sobrepõem."""
    fig.update_layout(legend=dict(orientation="v", x=1.01, y=1, xanchor="left", yanchor="top"),
                      margin=dict(r=10))
    return fig


def aderencia(df: pd.DataFrame) -> float:
    """Volume dos módulos (limitado às passagens) ÷ (passagens × nº de módulos), homologadas com passagem no mês."""
    base = df[df["HOMOLOGADA"] & (df["PASSAGENS"] > 0)]
    return razao(base["VOL_ADER"].sum(), base["PASSAGENS"].sum() * N_MOD)


def mod_por_passagem(df: pd.DataFrame) -> float:
    base = df[df["HOMOLOGADA"] & (df["PASSAGENS"] > 0)]
    return razao(base["VOL_ADER"].sum(), base["PASSAGENS"].sum())


def resumo_grupo(g: pd.DataFrame) -> pd.Series:
    com_uso = g[g["VOLUME_TOTAL"] > 0]
    return pd.Series({
        "Revendas": len(g),
        "Com uso": len(com_uso),
        "Aderência": aderencia(g) * 100,
        "Módulos por passagem": mod_por_passagem(g),
        "Amplitude média": com_uso["AMPLITUDE"].mean(),
        "Passagens": g["PASSAGENS"].sum(),
        "Volume 5 módulos": g["VOLUME_5MOD"].sum(),
        "OS Mobato ÷ DMS": razao(g["OS_MOBATO"].sum(), g["OS_DMS"].sum()) * 100,
    })


def por_grupo(df: pd.DataFrame, chaves, func) -> pd.Series:
    """func(grupo) para cada grupo, sempre como Series. groupby().apply muda de formato quando o filtro deixa
    o DataFrame vazio (ex.: uma revenda de marca não homologada), o que quebrava os gráficos."""
    nomes = chaves if isinstance(chaves, list) else [chaves]
    if df.empty:
        return pd.Series(dtype=float, index=pd.MultiIndex.from_arrays([[]] * len(nomes), names=nomes)
                         if len(nomes) > 1 else pd.Index([], name=nomes[0]))
    s = pd.Series({k: func(g) for k, g in df.groupby(chaves)}, dtype=float)
    return s.rename_axis(nomes)


def resumo_por(df: pd.DataFrame, chave: str) -> pd.DataFrame:
    """resumo_grupo por grupo; DataFrame vazio com as mesmas colunas quando não há linhas."""
    linhas = {k: resumo_grupo(g) for k, g in df.groupby(chave)}
    if not linhas:
        return pd.DataFrame(columns=resumo_grupo(df).index).rename_axis(chave)
    return pd.DataFrame(linhas).T.rename_axis(chave)


def aderencia_revenda(df: pd.DataFrame) -> pd.Series:
    a = df["VOL_ADER"] / (df["PASSAGENS"] * N_MOD) * 100
    return a.where(df["HOMOLOGADA"] & (df["PASSAGENS"] > 0))


# =============================================================================
# FORMATAÇÃO
# =============================================================================
def num(n: float) -> str:
    return "—" if pd.isna(n) else f"{n:,.0f}".replace(",", ".")


def pct(x: float) -> str:
    return "—" if pd.isna(x) else f"{x:.1%}".replace(".", ",")


def horas(x: float) -> str:
    return "—" if pd.isna(x) else f"{x:.1f} h".replace(".", ",")


def razao(a: float, b: float) -> float:
    return a / b if b else np.nan


def rotulo_mes(ts, parciais: set = frozenset()) -> str:
    ts = pd.Timestamp(ts)
    return f"{MESES[ts.month - 1]}/{ts:%y}" + ("*" if ts in parciais else "")


def meses_parciais(ini: pd.Timestamp, fim: pd.Timestamp) -> set:
    """Meses cortados pelo período escolhido (ou pelo dia de hoje)."""
    meses = pd.period_range(ini, fim, freq="M")
    ultimo_dia = min(fim, agora().normalize())
    return {m.to_timestamp() for m in meses
            if m.start_time.normalize() < ini or m.end_time.normalize() > ultimo_dia}


def delta_qtd(atual: float, anterior: float) -> tuple[str, str] | None:
    if not anterior:
        return None
    seta = "▲" if atual > anterior else "▼" if atual < anterior else "="
    return f"{seta} {num(abs(atual - anterior))} vs. anterior", ""


def delta_pp(atual: float, anterior: float, maior_melhor: bool = True) -> tuple[str, str] | None:
    if pd.isna(atual) or pd.isna(anterior):
        return None
    d = (atual - anterior) * 100
    tom = "" if abs(d) < 0.05 else ("bom" if (d > 0) == maior_melhor else "ruim")
    seta = "▲" if d > 0 else "▼" if d < 0 else "="
    return f"{seta} {abs(d):.1f} p.p. vs. anterior".replace(".", ",", 1), tom


def delta_h(atual: float, anterior: float) -> tuple[str, str] | None:
    if pd.isna(atual) or pd.isna(anterior):
        return None
    d = atual - anterior
    tom = "" if abs(d) < 0.05 else ("bom" if d < 0 else "ruim")
    seta = "▲" if d > 0 else "▼" if d < 0 else "="
    return f"{seta} {horas(abs(d))} vs. anterior", tom


# =============================================================================
# COMPONENTES VISUAIS
# =============================================================================
def kpis(itens: list[dict]) -> None:
    """Linha de cartões: dict(t=título, v=valor, d=(texto, tom) | None, c=cor da borda)."""
    blocos = []
    for i in itens:
        delta = ""
        if i.get("d"):
            texto, tom = i["d"]
            delta = f"<div class='kpi-d {tom}'>{html.escape(texto)}</div>"
        blocos.append(f"<div class='kpi' style='--c:{i.get('c', AZUL)}'>"
                      f"<div class='kpi-t'>{html.escape(i['t'])}</div>"
                      f"<div class='kpi-v'>{html.escape(i['v'])}</div>{delta}</div>")
    st.markdown(f"<div class='kpis'>{''.join(blocos)}</div>", unsafe_allow_html=True)


def card(chave: str, titulo: str, subtitulo: str | None = None):
    """Container branco com sombra e título; use com `with`."""
    c = st.container(key=f"card_{chave}")
    sub = f"<div class='card-s'>{html.escape(subtitulo)}</div>" if subtitulo else ""
    c.markdown(f"<div class='card-t'>{html.escape(titulo)}</div>{sub}", unsafe_allow_html=True)
    return c


def estilo(fig: go.Figure, altura: int = 300, legenda: bool = False, y_titulo: str | None = None) -> go.Figure:
    fig.update_layout(
        height=altura, margin=dict(l=4, r=8, t=28 if legenda else 12, b=4), separators=",.",
        paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", bargap=0.28, bargroupgap=0.08,
        font=dict(family="Source Sans Pro, Source Sans 3, Segoe UI, sans-serif", color=TINTA, size=13),
        showlegend=legenda, legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, title=None),
        hoverlabel=dict(bgcolor="#fff", font_color=TINTA),
    )
    fig.update_xaxes(showgrid=False, linecolor="#D5DEE2", title=None, tickfont=dict(color=TINTA_SUAVE))
    fig.update_yaxes(showgrid=True, gridcolor="#EDF1F3", zeroline=False, tickfont=dict(color=TINTA_SUAVE),
                     title=dict(text=y_titulo, font=dict(size=12, color=TINTA_SUAVE)) if y_titulo else None)
    return fig


def barras(x, y, cor=AZUL, horizontal=False, fmt="%{y:,.0f}", y_titulo=None, altura=300, contorno=None):
    texto = fmt.replace("%{y", "%{x") if horizontal else fmt
    fig = go.Figure(go.Bar(
        x=y if horizontal else x, y=x if horizontal else y, orientation="h" if horizontal else "v",
        marker=dict(color=cor, line=dict(color=contorno or cor, width=1 if contorno else 0)),
        texttemplate=texto, textposition="outside", cliponaxis=False,
        textfont=dict(color=TINTA, size=12.5), hovertemplate=texto + "<extra></extra>",
    ))
    fig = estilo(fig, altura, y_titulo=y_titulo)
    if horizontal:
        fig.update_yaxes(autorange="reversed", automargin=True)
        maior = max((len(str(r)) for r in x), default=10)
        fig.update_layout(margin=dict(l=min(340, 8 * maior), r=36))  # rótulos longos à esquerda, valor à direita
    return fig


def calor_fig(tab: pd.DataFrame, x: list, altura: int | None = None, qtd: pd.DataFrame | None = None) -> go.Figure:
    """Heatmap em % (0 a 100), branco até o azul. Com qtd, a célula mostra o % e, embaixo, a quantidade."""
    z = tab.values.astype(float)
    q = qtd.reindex(index=tab.index, columns=tab.columns).values if qtd is not None else np.full(z.shape, np.nan)
    texto = [[("" if np.isnan(v) else f"{v:.0f}%" + ("" if np.isnan(n) else f"<br>{num(n)}"))
              for v, n in zip(lz, lq)] for lz, lq in zip(z, q)]
    fig = go.Figure(go.Heatmap(
        z=z, x=x, y=list(tab.index), zmin=0, zmax=100, colorscale=[[0, "#F4F7F9"], [1, AZUL]], showscale=False,
        text=texto, texttemplate="%{text}", customdata=q, xgap=2, ygap=2,
        hovertemplate="%{y} · %{x}: %{z:.1f}% das passagens · %{customdata:,.0f} atendimentos<extra></extra>"))
    fig = estilo(fig, altura or 60 + 42 * len(tab))
    fig.update_yaxes(autorange="reversed")
    fig.update_layout(margin=dict(l=8 + 7 * max(len(str(i)) for i in tab.index)))  # nome do módulo inteiro
    return fig


def mapa_uf_fig(geo: dict, valores: pd.Series, escala: list, hover: dict) -> tuple[go.Figure, list]:
    """Mapa do Brasil por UF desenhado como polígonos (sem mapa-base externo, funciona em qualquer rede).

    valores: % por UF (0 a 100; NaN = cinza). escala: colorscale do plotly. hover: texto por UF.
    Devolve também a UF de cada traço, para saber em qual estado o usuário clicou.
    """
    from plotly.colors import sample_colorscale
    fig = go.Figure()
    for f in geo["features"]:
        uf, v = f["id"], valores.get(f["id"], np.nan)
        cor = "#E3E8EB" if pd.isna(v) else sample_colorscale(escala, [min(max(v, 0), 100) / 100])[0]
        g = f["geometry"]
        poligonos = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for k, poli in enumerate(poligonos):
            anel = poli[0]  # contorno externo
            fig.add_scatter(x=[c[0] for c in anel], y=[c[1] for c in anel], fill="toself", fillcolor=cor,
                            mode="lines", line=dict(color="white", width=1), hoveron="fills", name=uf,
                            text=hover.get(uf, uf), hoverinfo="text", showlegend=False, legendgroup=uf)
        p = f["properties"]
        # Sigla + % sobre um marcador quase invisível: é nele que o clique "pega" o estado
        fig.add_scatter(x=[p["lon"]], y=[p["lat"]], mode="markers+text", showlegend=False, customdata=[uf],
                        marker=dict(size=26, color="rgba(255,255,255,0.01)"), text=[uf + ("" if pd.isna(v) else f"<br>{v:.0f}%")],
                        textfont=dict(size=10, color=TINTA), hovertext=hover.get(uf, uf), hoverinfo="text")
    # barra de cores (traço invisível só para a legenda)
    fig.add_scatter(x=[None], y=[None], mode="markers", showlegend=False, hoverinfo="skip", marker=dict(
        colorscale=escala, cmin=0, cmax=100, color=[0], showscale=True,
        colorbar=dict(title=dict(text="Aderência"), ticksuffix="%", len=0.6, thickness=12)))
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False, scaleanchor="x", scaleratio=1)
    fig.update_layout(height=560, margin=dict(l=0, r=0, t=0, b=0), plot_bgcolor="rgba(0,0,0,0)",
                      paper_bgcolor="rgba(0,0,0,0)", hoverlabel=dict(bgcolor="white"),
                      font=dict(family="Source Sans Pro, sans-serif"), clickmode="event+select", dragmode=False)
    curva_uf = []
    for tr in fig.data:
        curva_uf.append(tr.customdata[0] if tr.customdata is not None else tr.name)
    return fig, curva_uf


def grafico(fig: go.Figure, chave: str) -> None:
    st.plotly_chart(fig, key=chave, config={"displayModeBar": False})


def ordenar(valores, ordem: list[str]) -> list[str]:
    presentes = set(valores)
    return [v for v in ordem if v in presentes] + sorted(presentes - set(ordem))



def selecao(fig: go.Figure, chave: str, eixo: str = "x") -> list:
    """Mostra o gráfico e devolve os rótulos das barras clicadas (vazio = nenhuma)."""
    evento = st.plotly_chart(fig, key=chave, on_select="rerun", selection_mode="points",
                             config={"displayModeBar": False})
    pontos = (evento or {}).get("selection", {}).get("points", []) if isinstance(evento, dict) else \
        getattr(getattr(evento, "selection", None), "points", []) or []
    return [p.get(eixo) for p in pontos if p.get(eixo) is not None]


def lista(df: pd.DataFrame, colunas: list, chave: str, altura: int = 320, extra: dict | None = None) -> None:
    config = dict(extra or {})
    rotulos = {"Início": "Início previsto", "Fim": "Fim previsto"}
    for c in colunas:  # toda coluna de data aparece como dia/mês/ano, onde quer que a lista seja usada
        if c in df.columns and pd.api.types.is_datetime64_any_dtype(df[c]):
            config.setdefault(c, st.column_config.DateColumn(rotulos.get(c, c), format="DD/MM/YYYY"))
    st.dataframe(df[colunas], hide_index=True, height=min(altura, 38 + 35 * max(len(df), 1)), key=chave,
                 column_config=config)


COL_PCT_BARRA = st.column_config.ProgressColumn(format="%.1f%%", min_value=0, max_value=100)


# =============================================================================
# APP
# =============================================================================
exigir_acesso()
try:
    D = carregar()
except Exception as e:
    st.error(f"Não foi possível ler a base de uso: {e}")
    st.button("Tentar de novo", on_click=carregar.clear)
    st.stop()

rev_todas, rm_todas, meses_df, parciais = D["rev"], D["rm"], D["meses"], D["parciais"]
N_MOD = len(D["mod_ader"]) or 5
lista_meses = meses_df["MES"].tolist()
completos = [m for m in lista_meses if m not in parciais] or lista_meses
hoje = agora().normalize()

with st.sidebar:
    st.caption(f"Conectado como {st.user.email}")
    ini_m, fim_m = st.select_slider("Período", options=lista_meses,
                                    value=(lista_meses[max(0, lista_meses.index(completos[-1]) - 11)], completos[-1]),
                                    format_func=lambda m: rotulo(m, parciais))
    so_ativas = st.toggle("Só revendas ativas", value=True)
    if D["n_bi"]:
        st.caption(f"{D['n_bi']} revendas de BI (nome terminando em \"- BI\") ficam fora de todo o painel.")

    def multi(rotulo_f: str, coluna: str, base: pd.DataFrame) -> list:
        opcoes = sorted(base[coluna].dropna().unique())
        chave = f"f_{coluna}"
        if chave in st.session_state:  # descarta o que não existe mais depois de mudar outro filtro
            st.session_state[chave] = [v for v in st.session_state[chave] if v in opcoes]
        return st.multiselect(rotulo_f, opcoes, placeholder="Todas", key=chave)

    # Clique no mapa de estados: aplica a UF aqui, antes de o filtro ser desenhado
    if "uf_do_mapa" in st.session_state:
        st.session_state["f_UF"] = [st.session_state.pop("uf_do_mapa")]

    # Cada filtro só oferece as opções que sobram depois dos anteriores
    base_f = rev_todas[rev_todas["ATIVA"] == "Sim"] if so_ativas else rev_todas
    filtrada = base_f
    selecoes = {}
    for rotulo_f, coluna in (("Montadora", "MONTADORA"), ("Marca", "MARCA"), ("Região", "REGIAO"),
                             ("Regional", "REGIONAL"), ("UF", "UF"), ("Grupo", "GRUPO")):
        selecoes[coluna] = multi(rotulo_f, coluna, filtrada)
        if selecoes[coluna]:
            filtrada = filtrada[filtrada[coluna].isin(selecoes[coluna])]
    rotulos = filtrada["REVENDA"] + " (" + filtrada["CIDADE"] + "/" + filtrada["UF"] + ")"
    rotulos = rotulos.where(~rotulos.duplicated(keep=False), rotulos + " · " + filtrada["CHAVE"])  # homônimas
    chave_por_rotulo = dict(zip(rotulos, filtrada["CHAVE"]))
    escolhidas = st.multiselect("Revenda", sorted(chave_por_rotulo), placeholder="Todas")
    selecoes["CHAVE"] = [chave_por_rotulo[r] for r in escolhidas]
    st.divider()
    if st.button("Recarregar dados", use_container_width=True):
        carregar.clear()
        st.rerun()
    st.button("Sair", on_click=st.logout, use_container_width=True)

rev = base_f
for col, sel in selecoes.items():
    if sel:
        rev = rev[rev[col].isin(sel)]
atrib = ["CHAVE", "REVENDA", "GRUPO", "REGIAO", "MONTADORA", "MARCA", "CIDADE", "UF", "REGIONAL", "GESTOR", "HOMOLOGADA", "ATIVA",
         "DATA_PRIMEIRO_ATENDIMENTO", "DATA_ULTIMO_ATENDIMENTO", "DIAS_SEM_USO"]
rm = rm_todas[rm_todas["CHAVE"].isin(rev["CHAVE"])].merge(rev[atrib], on="CHAVE")
periodo = lista_meses[lista_meses.index(ini_m):lista_meses.index(fim_m) + 1]
rm_per = rm[rm["MES"].isin(periodo)]
mes_ref = fim_m
mes_ant = lista_meses[lista_meses.index(mes_ref) - 1] if lista_meses.index(mes_ref) > 0 else None
ref, ant = rm[rm["MES"] == mes_ref], rm[rm["MES"] == mes_ant] if mes_ant else rm.iloc[0:0]

obs_parcial = (f" — {rotulo(mes_ref, parciais)} é parcial: volumes ainda crescem até o fim do mês; "
               "aderência e proporções já são comparáveis") if mes_ref in parciais else ""
st.markdown(
    f"<div class='hdr'><div><h1>Uso da ferramenta</h1>"
    f"<p>Mês de referência: {rotulo(mes_ref, parciais)} (último mês do período) · {num(len(rev))} revendas no "
    f"filtro{html.escape(obs_parcial)}</p></div><div class='lido'>Base lida às {D['lido_em']:%H:%M}</div></div>",
    unsafe_allow_html=True)

abas = st.tabs(["Visão geral", "Montadoras e regionais", "Por revenda", "Orçamento complementar",
                "Entrega impecável", "Alertas", "Revendas", "Relatório PDF"])
aba_geral, aba_mont, aba_rev, aba_comp, aba_ent, aba_alert, aba_lista, aba_pdf = abas

# ---------- Visão geral ----------
with aba_geral:
    r, a = resumo_grupo(ref), resumo_grupo(ant)
    kpis([
        dict(t="Revendas usando no mês", v=f"{num(r['Com uso'])} de {num(r['Revendas'])}",
             d=delta_qtd(r["Com uso"], a["Com uso"]) if mes_ant else None),
        dict(t="Aderência (homologadas)", v=pct(r["Aderência"] / 100), c=LIMA,
             d=delta_pp(r["Aderência"] / 100, a["Aderência"] / 100) if mes_ant else None),
        dict(t="Módulos por passagem", v="—" if pd.isna(r["Módulos por passagem"])
             else f"{r['Módulos por passagem']:.2f}".replace(".", ","), c=CIANO),
        dict(t=f"Amplitude média (de {N_MOD} módulos)", v="—" if pd.isna(r["Amplitude média"])
             else f"{r['Amplitude média']:.1f}".replace(".", ","), c=AZUL_ESCURO),
        dict(t="OS via Mobato ÷ OS do DMS", v=pct(r["OS Mobato ÷ DMS"] / 100), c=AZUL),
    ])
    st.caption(f"Aderência = uso dos {N_MOD} módulos ({', '.join(D['mod_ader'])}) ÷ (passagens × {N_MOD}), "
               "só nas marcas homologadas e nas revendas com passagem no DMS no mês. Cada módulo conta uma vez "
               "por atendimento (um checklist, um orçamento, uma entrega) e no máximo uma vez por passagem, então "
               f"a aderência vai de 0% a 100% (100% = os {N_MOD} módulos em toda passagem).")

    evol = resumo_por(rm_per, "MES").reindex(periodo)
    rot = [rotulo(m, parciais) for m in periodo]
    e, d = st.columns(2, gap="medium")
    with e, card("g_ader", "Aderência por mês", f"Homologadas. Linha tracejada: meta de {META_ADERENCIA:.0%}"):
        fig = go.Figure(go.Scatter(x=rot, y=evol["Aderência"], mode="lines+markers+text", line=dict(color=AZUL, width=3),
                                   text=[f"{v:.0f}%" if pd.notna(v) else "" for v in evol["Aderência"]],
                                   textposition="top center", hovertemplate="%{y:.1f}%<extra></extra>"))
        fig.add_hline(y=META_ADERENCIA * 100, line_dash="dash", line_color=TINTA_SUAVE)
        estilo(fig, 300, y_titulo="%")
        fig.update_yaxes(range=[0, 100])
        grafico(fig, "g_ader")
    with d, card("g_usando", "Revendas usando a ferramenta por mês", "Com pelo menos um registro em qualquer módulo"):
        grafico(barras(rot, evol["Com uso"].values, cor=CIANO, contorno=AZUL, y_titulo="Revendas"), "g_usando")

    with card("g_calor", "Uso de cada módulo por mês",
              "Em cima: % das passagens em que o módulo foi usado. Embaixo: atendimentos com o módulo. "
              "Homologadas. * = mês parcial"):
        uso_ader = D["uso"][D["uso"]["CHAVE"].isin(rev["CHAVE"]) & D["uso"]["MES"].isin(periodo)
                            & D["uso"]["MODULO"].isin(D["mod_ader"])]
        calor = relatorio_uso.modulos_por_mes(uso_ader, rm_per, D["mod_ader"], periodo)
        if calor.isna().all().all():
            st.info("Nenhuma revenda homologada com passagens no período.")
        else:
            qtd_calor = relatorio_uso.modulos_por_mes(uso_ader, rm_per, D["mod_ader"], periodo, quantidade=True)
            grafico(calor_fig(calor, rot, altura=80 + 56 * len(calor), qtd=qtd_calor), "g_calor")

    with card("g_mod", "Volume por módulo e mês", "Atendimentos com o módulo no mês. * = mês parcial"):
        todos_mod = st.toggle("Incluir módulos fora da aderência", value=False, key="tg_mod")
        uso_per = D["uso"][D["uso"]["CHAVE"].isin(rev["CHAVE"]) & D["uso"]["MES"].isin(periodo)]
        if not todos_mod:
            uso_per = uso_per[uso_per["MODULO"].isin(D["mod_ader"])]
        piv = uso_per.pivot_table(index="MES", columns="MODULO", values="QTD", aggfunc="sum").reindex(periodo).fillna(0)
        cores = [AZUL, CIANO, LIMA, LIMA_ESCURO, AZUL_ESCURO, "#9DB4BF", "#C9D6DD", "#E1E8EC"]
        fig = go.Figure()
        for i, mod in enumerate([m for m in D["ordem_mod"] if m in piv.columns]):
            fig.add_bar(name=mod + ("" if mod in D["mod_ader"] else " (fora da aderência)"), x=rot, y=piv[mod],
                        marker_color=cores[i % len(cores)])
        fig.update_layout(barmode="stack")
        grafico(legenda_direita(estilo(fig, 360, legenda=True, y_titulo="Atendimentos")), "g_mod")

# ---------- Montadoras e regionais ----------
def tabela_grupo(col: str, chave_t: str) -> None:
    atual = resumo_por(ref, col)
    anterior = resumo_por(ant, col) if mes_ant else None
    if anterior is not None:
        atual["Δ aderência (p.p.)"] = atual["Aderência"] - anterior["Aderência"].reindex(atual.index)
    st.dataframe(atual.sort_values("Revendas", ascending=False).reset_index(), hide_index=True, key=chave_t,
                 column_config={
                     "Aderência": COL_PCT_BARRA, "OS Mobato ÷ DMS": st.column_config.NumberColumn(format="%.0f%%"),
                     "Módulos por passagem": st.column_config.NumberColumn(format="%.2f"),
                     "Amplitude média": st.column_config.NumberColumn(format="%.1f"),
                     "Δ aderência (p.p.)": st.column_config.NumberColumn(format="%+.1f"),
                     **{c: st.column_config.NumberColumn(format="%d") for c in
                        ("Revendas", "Com uso", "Passagens", "Volume 5 módulos")}})


with aba_mont:
    hom = ref[ref["HOMOLOGADA"]]
    with card("m_bar", f"Aderência por montadora homologada em {rotulo(mes_ref, parciais)}",
              f"Linha tracejada: meta de {META_ADERENCIA:.0%}"):
        por_m = por_grupo(hom, "MONTADORA", aderencia).mul(100).dropna().sort_values()
        if por_m.empty:
            st.info("Nenhuma revenda homologada com passagens no mês.")
        else:
            fig = barras(por_m.index, por_m.values, horizontal=True, fmt="%{x:.0f}%",
                         cor=[ALERTA if v < META_ADERENCIA * 100 else LIMA for v in por_m.values],
                         altura=max(260, 40 * len(por_m)))
            fig.update_traces(texttemplate="%{x:.0f}%")
            fig.add_vline(x=META_ADERENCIA * 100, line_dash="dash", line_color=TINTA_SUAVE)
            grafico(fig, "g_mont")
    with card("m_mod", f"Uso de cada módulo por passagem em {rotulo(mes_ref, parciais)}",
              "Registros do módulo (até 1 por passagem) ÷ passagens, nas homologadas com passagem no mês. Mostra em qual módulo "
              "está a diferença entre as montadoras"):
        hom_p = hom[hom["PASSAGENS"] > 0]
        uso_ref = D["uso"][(D["uso"]["MES"] == mes_ref) & D["uso"]["MODULO"].isin(D["mod_ader"])
                           & D["uso"]["CHAVE"].isin(hom_p["CHAVE"])].merge(hom_p[["CHAVE", "MONTADORA", "PASSAGENS"]],
                                                                           on="CHAVE")
        uso_ref["QTD"] = np.minimum(uso_ref["QTD"], uso_ref["PASSAGENS"])  # no máximo 1 registro por passagem
        if hom_p.empty:
            st.info("Nenhuma revenda homologada com passagens no mês.")
        else:
            por_mod = (uso_ref.pivot_table(index="MONTADORA", columns="MODULO", values="QTD", aggfunc="sum")
                       .reindex(columns=D["mod_ader"]).fillna(0))
            passagens_m = hom_p.groupby("MONTADORA")["PASSAGENS"].sum()
            por_mod = por_mod.reindex(passagens_m.index).fillna(0).div(passagens_m, axis=0).mul(100)
            por_mod["Aderência"] = por_mod.mean(axis=1)
            por_mod = por_mod.sort_values("Aderência", ascending=False)
            st.dataframe(por_mod.round(1).reset_index(), hide_index=True, key="t_mod_mont",
                         column_config={c: st.column_config.ProgressColumn(c, format="%.0f%%", min_value=0, max_value=100)
                                        for c in list(D["mod_ader"]) + ["Aderência"]})

    with card("m_tab", "Por montadora", "Mês de referência; Δ comparado ao mês anterior"):
        tabela_grupo("MONTADORA", "t_mont")
    with card("m_evol", "Aderência por montadora ao longo do período", "Homologadas"):
        ev = por_grupo(rm_per[rm_per["HOMOLOGADA"]], ["MONTADORA", "MES"], aderencia).mul(100)
        ev = ev.unstack("MONTADORA").reindex(periodo) if not ev.empty else pd.DataFrame(index=periodo)
        if ev.empty or ev.columns.empty:
            st.info("Nenhuma revenda homologada no filtro.")
        else:
            fig = go.Figure()
            for i, mont in enumerate(ev.columns):
                fig.add_scatter(x=rot, y=ev[mont], name=mont, mode="lines+markers",
                                line=dict(width=2.5, color=[AZUL, LIMA_ESCURO, CIANO, ALERTA, AZUL_ESCURO, "#9DB4BF",
                                                            "#E0A100"][i % 7]))
            grafico(estilo(fig, 340, legenda=True, y_titulo="%"), "g_mont_evol")
    with card("m_mapa", f"Adoção por estado em {rotulo(mes_ref, parciais)}",
              f"Cor = aderência das revendas homologadas do estado: vermelho abaixo da meta de {META_ADERENCIA:.0%}, "
              "azul acima. Cinza = nenhuma revenda homologada com passagem no mês"):
        geo = geo_uf()
        if geo is None:
            st.info("O arquivo do mapa (assets/br_uf.geojson) não está no repositório.")
        else:
            hom_uf = ref[ref["HOMOLOGADA"] & (ref["PASSAGENS"] > 0)]
            por_uf = hom_uf.groupby("UF").agg(revendas=("CHAVE", "nunique"), passagens=("PASSAGENS", "sum"),
                                              vol=("VOL_ADER", "sum"))
            por_uf["ader"] = por_uf["vol"] / (por_uf["passagens"] * N_MOD) * 100
            # Oportunidade: usos de módulo que faltaram para 100% (passagens × módulos − usos)
            por_uf["faltando"] = por_uf["passagens"] * N_MOD - por_uf["vol"]
            props = {f["id"]: f["properties"] for f in geo["features"]}
            ufs = list(props)
            todas = pd.DataFrame(index=ufs).join(por_uf)
            escala = [[0, ALERTA], [META_ADERENCIA * 0.6, "#F1948A"], [META_ADERENCIA, "#F4F7F9"], [1, AZUL]]
            fig, curva_uf = mapa_uf_fig(geo, todas["ader"], escala, hover={
                u: (f"<b>{props[u]['nome']}</b> · aderência {todas.at[u, 'ader']:.0f}%<br>"
                    f"{num(todas.at[u, 'revendas'])} revendas · {num(todas.at[u, 'passagens'])} passagens<br>"
                    f"{num(todas.at[u, 'faltando'])} usos de módulo faltando")
                if pd.notna(todas.at[u, "ader"]) else f"<b>{props[u]['nome']}</b>: sem revenda homologada com passagem"
                for u in ufs})
            e, d = st.columns([11, 9], gap="medium")
            with e:
                # A chave muda a cada clique aplicado: assim a seleção do gráfico zera e não reaplica o filtro sozinha
                versao = st.session_state.get("mapa_versao", 0)
                evento = st.plotly_chart(fig, key=f"g_mapa_uf_{versao}", on_select="rerun", selection_mode="points",
                                         config={"displayModeBar": False})
                pontos = evento.get("selection", {}).get("points", []) if evento else []
                if pontos:
                    pt = pontos[0]
                    dado = pt.get("customdata")
                    uf_clicada = dado[0] if isinstance(dado, list) and dado else dado
                    if not uf_clicada and pt.get("curve_number") is not None and pt["curve_number"] < len(curva_uf):
                        uf_clicada = curva_uf[pt["curve_number"]]
                    if uf_clicada in por_uf.index and selecoes.get("UF") != [uf_clicada]:
                        st.session_state["uf_do_mapa"] = uf_clicada
                        st.session_state["mapa_versao"] = versao + 1
                        st.rerun()
                if selecoes.get("UF"):
                    st.caption(f"Filtrando por: {', '.join(selecoes['UF'])}. Para voltar, clique em "
                               "\"Ver todos os estados\" ou limpe o filtro UF na barra lateral.")
                    st.button("Ver todos os estados", key="mapa_limpar", on_click=lambda: st.session_state.update(
                        {"f_UF": [], "mapa_versao": st.session_state.get("mapa_versao", 0) + 1}))
                else:
                    st.caption("Clique na sigla de um estado para filtrar o painel inteiro por ele.")
            with d:
                st.markdown("**Onde trabalhar primeiro**")
                st.caption("Estados com mais usos de módulo faltando para chegar a 100% (passagens × "
                           f"{N_MOD} módulos − usos). Junta tamanho e aderência: muita passagem com pouco uso fica no topo.")
                prior = (por_uf.sort_values("faltando", ascending=False)
                         .assign(UF=lambda t: t.index)
                         [["UF", "revendas", "passagens", "ader", "faltando"]])
                st.dataframe(prior, hide_index=True, key="t_mapa_uf", height=min(480, 38 + 35 * len(prior)),
                             column_config={
                    "UF": st.column_config.TextColumn("UF", width="small"),
                    "revendas": st.column_config.NumberColumn("Revendas", format="%d", width="small"),
                    "passagens": st.column_config.NumberColumn("Passagens", format="%d", width="small"),
                    "ader": st.column_config.NumberColumn("Aderência", format="%.0f%%", width="small"),
                    "faltando": st.column_config.NumberColumn("Faltando", format="%d", width="small",
                                                         help="Usos de módulo que faltaram para 100%")})
                if len(selecoes.get("UF") or []) == 1:
                    rv = hom_uf.assign(ader=lambda t: t["VOL_ADER"] / (t["PASSAGENS"] * N_MOD) * 100,
                                       faltando=lambda t: t["PASSAGENS"] * N_MOD - t["VOL_ADER"])
                    rv = rv.sort_values("faltando", ascending=False)[["REVENDA", "PASSAGENS", "ader", "faltando"]]
                    st.markdown(f"**Revendas de {selecoes['UF'][0]}**")
                    st.dataframe(rv, hide_index=True, key="t_mapa_rev", height=min(420, 38 + 35 * len(rv)),
                                 column_config={
                        "REVENDA": st.column_config.TextColumn("Revenda", width="medium"),
                        "PASSAGENS": st.column_config.NumberColumn("Passagens", format="%d", width="small"),
                        "ader": st.column_config.NumberColumn("Aderência", format="%.0f%%", width="small"),
                        "faltando": st.column_config.NumberColumn("Faltando", format="%d", width="small")})

    with card("r_tab", "Por regional", "Regional da carteira da revenda (UF e cidade)"):
        tabela_grupo("REGIONAL", "t_reg")
    with card("rg_tab", "Por região", "Região do país pela UF da revenda"):
        tabela_grupo("REGIAO", "t_regiao")
    with card("gr_tab", "Por grupo", "Grupos econômicos do filtro"):
        tabela_grupo("GRUPO", "t_grupo")
    with card("ma_tab", "Por marca", "Todas as marcas do filtro"):
        tabela_grupo("MARCA", "t_marca")

# ---------- Por revenda ----------
with aba_rev:
    rk = ref.copy()
    rk["Aderência"] = aderencia_revenda(rk)
    ant_ader = aderencia_revenda(ant).set_axis(ant["CHAVE"]) if mes_ant else pd.Series(dtype=float)
    rk["Δ aderência (p.p.)"] = rk["Aderência"] - rk["CHAVE"].map(ant_ader)
    rk["Volume anterior"] = rk["CHAVE"].map(ant.set_index("CHAVE")["VOLUME_5MOD"]) if mes_ant else np.nan
    opcoes = rk.sort_values("REVENDA")
    escolha = st.selectbox("Ver detalhe da revenda", opcoes["CHAVE"], index=None, placeholder="Busque pelo nome",
                           format_func=lambda k: f"{opcoes.set_index('CHAVE').at[k, 'REVENDA']} ({k})")
    if escolha:
        hist = rm[rm["CHAVE"] == escolha].set_index("MES").reindex(lista_meses).fillna(0)
        info = rev.set_index("CHAVE").loc[escolha]
        st.markdown(f"**{html.escape(info['REVENDA'])}** · {html.escape(info['MARCA'])} · "
                    f"{html.escape(info['CIDADE'])}/{html.escape(info['UF'])} · {html.escape(info['REGIONAL'])}"
                    + ("" if info["HOMOLOGADA"] else " · marca não homologada (sem aderência)"))
        lin = rk[rk["CHAVE"] == escolha].iloc[0]
        kpis([
            dict(t=f"Aderência em {rotulo(mes_ref, parciais)}", v=pct(lin["Aderência"] / 100), c=LIMA,
                 d=delta_pp(lin["Aderência"] / 100, lin["Aderência"] / 100 - lin["Δ aderência (p.p.)"] / 100)
                 if pd.notna(lin["Δ aderência (p.p.)"]) else None),
            dict(t="Passagens no mês", v=num(lin["PASSAGENS"]), c=CIANO),
            dict(t=f"Volume dos {N_MOD} módulos", v=num(lin["VOLUME_5MOD"]),
                 d=delta_qtd(lin["VOLUME_5MOD"], lin["Volume anterior"]) if pd.notna(lin["Volume anterior"]) else None),
            dict(t="Módulos usados no mês", v=f"{int(lin['AMPLITUDE'])} de {N_MOD}", c=AZUL_ESCURO),
            dict(t="Último atendimento", v="—" if pd.isna(info["DATA_ULTIMO_ATENDIMENTO"])
                 else f"{info['DATA_ULTIMO_ATENDIMENTO']:%d/%m/%Y}", c=AZUL),
        ])
        e, d = st.columns([3, 2], gap="medium")
        rm_rev = rm[rm["CHAVE"] == escolha]
        if info["HOMOLOGADA"] and rm_rev["PASSAGENS"].sum() > 0:
            with e, card("rv_heat", "Uso de cada módulo por mês",
                         "% das passagens do mês com o módulo e, embaixo, quantos atendimentos"):
                u_rev = D["uso"][(D["uso"]["CHAVE"] == escolha) & D["uso"]["MODULO"].isin(D["mod_ader"])]
                calor_rev = relatorio_uso.modulos_por_mes(u_rev, rm_rev, D["mod_ader"], lista_meses)
                qtd_rev = relatorio_uso.modulos_por_mes(u_rev, rm_rev, D["mod_ader"], lista_meses, quantidade=True)
                grafico(calor_fig(calor_rev, [rotulo(m, parciais) for m in lista_meses], altura=360, qtd=qtd_rev),
                        "g_heat")
        else:
            with e, card("rv_heat", "Uso por módulo e mês", "Atendimentos com o módulo; marca sem aderência calculada"):
                u = D["uso"][D["uso"]["CHAVE"] == escolha].pivot_table(index="MODULO", columns="MES", values="QTD",
                                                                        aggfunc="sum")
                u = u.reindex(index=D["ordem_mod"], columns=lista_meses).fillna(0)
                fig = go.Figure(go.Heatmap(
                    z=u.values, x=[rotulo(m, parciais) for m in lista_meses], y=u.index,
                    colorscale=[[0, "#F4F7F9"], [0.0001, "#D6EEF3"], [1, AZUL]], showscale=False,
                    text=u.values.astype(int), texttemplate="%{text}", hovertemplate="%{y} · %{x}: %{z}<extra></extra>"))
                fig.update_yaxes(autorange="reversed")
                grafico(estilo(fig, 330), "g_heat")
        with d, card("rv_ader", "Aderência e passagens por mês"):
            a_hist = (hist["VOL_ADER"] / (hist["PASSAGENS"] * N_MOD) * 100).where(hist["PASSAGENS"] > 0)
            fig = go.Figure()
            fig.add_bar(x=[rotulo(m, parciais) for m in lista_meses], y=hist["PASSAGENS"], name="Passagens",
                        marker_color="#D6EEF3")
            fig.add_scatter(x=[rotulo(m, parciais) for m in lista_meses], y=a_hist, name="Aderência (%)",
                            yaxis="y2", mode="lines+markers", line=dict(color=LIMA_ESCURO, width=3))
            fig.update_layout(yaxis2=dict(overlaying="y", side="right"))
            estilo(fig, 330, legenda=True, y_titulo="Passagens")
            fig.update_layout(yaxis2=dict(showgrid=False, ticksuffix="%", rangemode="tozero"))
            grafico(fig, "g_rv_ader")

    with card("rv_rank", f"Revendas em {rotulo(mes_ref, parciais)}", "Da menor para a maior aderência; "
              "marcas não homologadas ficam sem aderência"):
        lista(rk.sort_values(["Aderência", "VOLUME_5MOD"], na_position="last"),
              ["REVENDA", "GRUPO", "MONTADORA", "MARCA", "UF", "REGIONAL", "PASSAGENS", "VOLUME_5MOD", "Aderência",
               "Δ aderência (p.p.)", "AMPLITUDE", "OS_MOBATO", "OS_DMS", "DATA_ULTIMO_ATENDIMENTO"],
              "l_rank", altura=520,
              extra={"REVENDA": "Revenda", "GRUPO": "Grupo", "MONTADORA": "Montadora", "MARCA": "Marca",
                     "REGIONAL": "Regional",
                     "PASSAGENS": st.column_config.NumberColumn("Passagens", format="%d"),
                     "VOLUME_5MOD": st.column_config.NumberColumn(f"Volume {N_MOD} módulos", format="%d"),
                     "Aderência": COL_PCT_BARRA,
                     "Δ aderência (p.p.)": st.column_config.NumberColumn(format="%+.1f"),
                     "AMPLITUDE": st.column_config.NumberColumn("Módulos usados", format="%d"),
                     "OS_MOBATO": st.column_config.NumberColumn("OS Mobato", format="%d"),
                     "OS_DMS": st.column_config.NumberColumn("OS DMS", format="%d"),
                     "DATA_ULTIMO_ATENDIMENTO": st.column_config.DateColumn("Último atendimento", format="DD/MM/YYYY")})

    with card("rv_mapa", f"Mapa de uso por módulo em {rotulo(mes_ref, parciais)}",
              "Atendimentos com cada módulo e, entre parênteses, o % das passagens (um por atendimento); "
              "a cor segue o %. Só marcas homologadas com passagem no mês. Também sai no relatório PDF"):
        u_ref = D["uso"][(D["uso"]["MES"] == mes_ref) & D["uso"]["CHAVE"].isin(rev["CHAVE"])
                         & D["uso"]["MODULO"].isin(D["mod_ader"])]
        mapa = relatorio_uso.mapa_modulos(u_ref, ref, D["mod_ader"])
        if mapa.empty:
            st.info("Nenhuma revenda homologada com passagens no mês.")
        else:
            info_rev = rev.set_index("CHAVE")[["REVENDA", "MARCA", "UF"]]
            mapa = (info_rev.join(mapa, how="inner").sort_values("PASSAGENS", ascending=False)
                    .rename(columns={"REVENDA": "Revenda", "MARCA": "Marca", "PASSAGENS": "Passagens"}))
            mapa = mapa.reset_index(drop=True)
            # Célula: "quantidade (%)"; a cor vem do % (gmap), não do texto
            exibe = mapa[["Revenda", "Marca", "UF", "Passagens"]].copy()
            for m in D["mod_ader"]:
                exibe[m] = [f"{num(q)} ({p:.0f}%)" for q, p in zip(mapa[f"QTD {m}"], mapa[m])]
            exibe["Aderência"] = mapa["Aderência"]
            estilo_mapa = exibe.style.format(num, subset=["Passagens"]).format("{:.0f}%", subset=["Aderência"])
            for c in D["mod_ader"] + ["Aderência"]:
                estilo_mapa = estilo_mapa.background_gradient(cmap=MAPA_CORES, vmin=0, vmax=100, subset=[c],
                                                              gmap=mapa[c].to_numpy())
            st.dataframe(estilo_mapa, hide_index=True, key="t_mapa", height=min(560, 38 + 35 * len(mapa)))

# ---------- Orçamento complementar ----------
with aba_comp:
    comp = D["comp"]
    comp = comp[comp["CHAVE"].isin(rev["CHAVE"]) & comp["MES"].isin(periodo)].merge(rev[atrib], on="CHAVE") \
        if not comp.empty else comp
    if comp.empty:
        st.info("Nenhum orçamento complementar no período e filtros escolhidos.")
    else:
        descartados = int(comp["ITENS_DESCARTADOS"].sum()) if "ITENS_DESCARTADOS" in comp.columns else 0
        tot = comp[COLS_COMP].sum()
        val = lambda s: tot[f"PECA_{s}"] + tot[f"SERVICO_{s}"]  # noqa: E731
        if descartados:
            st.caption(f"{num(descartados)} itens com valor de preenchimento inválido (ex.: 999 horas a R$ 99.999/h) "
                       "ficaram fora das somas.")
        st.caption(f"Período: {rotulo(periodo[0], parciais)} a {rotulo(periodo[-1], parciais)}. Valores com desconto. "
                   "Aprovação: aceite do cliente (aprovado, reprovado ou ainda pendente).")
        kpis([
            dict(t="Orçamentos complementares", v=num(tot["QTD_OC"])),
            dict(t="Taxa de aprovação", v=pct(razao(tot["QTD_OC_APROVADO"], tot["QTD_OC_APROVADO"] + tot["QTD_OC_REPROVADO"])),
                 c=LIMA, d=(f"{num(tot['QTD_OC_PENDENTE'])} pendentes", "")),
            dict(t="Valor aprovado", v=reais(val("APROVADO")), c=LIMA_ESCURO,
                 d=(f"peças {reais(tot['PECA_APROVADO'])} · serviços {reais(tot['SERVICO_APROVADO'])}", "")),
            dict(t="Valor reprovado", v=reais(val("REPROVADO")), c=ALERTA,
                 d=(f"pendente {reais(val('PENDENTE'))}", "")),
        ])
        with card("c_mes", "Valor por mês", "Peças + serviços, por situação do aceite"):
            pm = comp.groupby("MES")[COLS_COMP].sum().reindex(periodo).fillna(0)
            fig = go.Figure()
            for s, nome, cor in (("APROVADO", "Aprovado", LIMA), ("REPROVADO", "Reprovado", ALERTA),
                                 ("PENDENTE", "Pendente", "#C9D6DD")):
                fig.add_bar(x=[rotulo(m, parciais) for m in periodo], y=pm[f"PECA_{s}"] + pm[f"SERVICO_{s}"],
                            name=nome, marker_color=cor, hovertemplate="R$ %{y:,.0f}<extra></extra>")
            fig.update_layout(barmode="stack")
            grafico(estilo(fig, 320, legenda=True, y_titulo="R$"), "g_comp_mes")

        def tabela_comp(col: str, chave_t: str, top: int | None = None) -> None:
            # "gerado" fica fora até o valor ser validado (soma de R$ 1 bi no período não confere)
            t = comp.groupby(col)[[c for c in COLS_COMP if not c.endswith("_GERADO")]].sum()
            t["Taxa de aprovação"] = (t["QTD_OC_APROVADO"] / (t["QTD_OC_APROVADO"] + t["QTD_OC_REPROVADO"]) * 100)
            t = t.sort_values("PECA_APROVADO", ascending=False)
            t = t.head(top) if top else t
            nomes = {"QTD_OC": "Orçamentos", "QTD_OC_APROVADO": "Aprovados", "QTD_OC_REPROVADO": "Reprovados",
                     "QTD_OC_PENDENTE": "Pendentes", "PECA_APROVADO": "Peças aprovado",
                     "PECA_REPROVADO": "Peças reprovado", "PECA_PENDENTE": "Peças pendente",
                     "SERVICO_APROVADO": "Serviços aprovado",
                     "SERVICO_REPROVADO": "Serviços reprovado", "SERVICO_PENDENTE": "Serviços pendente"}
            t = t.rename(columns=nomes).reset_index()
            st.dataframe(t, hide_index=True, key=chave_t, height=min(520, 38 + 35 * len(t)), column_config={
                "Taxa de aprovação": COL_PCT_BARRA,
                **{c: st.column_config.NumberColumn(format="%d") for c in ("Orçamentos", "Aprovados", "Reprovados",
                                                                            "Pendentes")},
                **{c: st.column_config.NumberColumn(c + " (R$)", format="localized") for c in nomes.values()
                   if c.startswith(("Peças", "Serviços"))}})

        with card("c_mont", "Por montadora"):
            tabela_comp("MONTADORA", "t_comp_mont")
        with card("c_rev", "Por revenda", "Ordenado pelo valor de peças aprovado"):
            tabela_comp("REVENDA", "t_comp_rev")

# ---------- Entrega impecável ----------
with aba_ent:
    ent = D["ent"]
    ent = ent[ent["CHAVE"].isin(rev["CHAVE"]) & ent["MES"].isin(periodo)].merge(rev[atrib], on="CHAVE") \
        if not ent.empty else ent
    st.caption("Checklists de entrega de veículo (departamento VE) das marcas Stellantis, por categoria.")
    if ent.empty:
        st.info("Nenhuma execução no período e filtros escolhidos.")
    else:
        kpis([dict(t="Execuções no período", v=num(ent["QTD"].sum())),
              dict(t="Revendas com execução", v=num(ent["CHAVE"].nunique()), c=CIANO),
              dict(t="Categorias", v=num(ent["CATEGORIA"].nunique()), c=AZUL_ESCURO)])
        with card("e_mes", "Execuções por mês e categoria"):
            pe = ent.pivot_table(index="MES", columns="CATEGORIA", values="QTD", aggfunc="sum").reindex(periodo).fillna(0)
            fig = go.Figure()
            for i, cat in enumerate(pe.sum().sort_values(ascending=False).index):
                fig.add_bar(x=[rotulo(m, parciais) for m in periodo], y=pe[cat], name=cat,
                            marker_color=[AZUL, CIANO, LIMA, LIMA_ESCURO, AZUL_ESCURO, "#9DB4BF", "#C9D6DD"][i % 7])
            fig.update_layout(barmode="stack")
            grafico(legenda_direita(estilo(fig, 340, legenda=True, y_titulo="Execuções")), "g_ent")
        with card("e_rev", "Por revenda e categoria", "Execuções no período"):
            pr = ent.pivot_table(index=["REVENDA", "MARCA", "UF"], columns="CATEGORIA", values="QTD",
                                 aggfunc="sum").fillna(0).astype(int)
            pr["Total"] = pr.sum(axis=1)
            pr = pr.sort_values("Total", ascending=False).reset_index()
            st.dataframe(pr, hide_index=True, key="t_ent", height=min(560, 38 + 35 * len(pr)))

# ---------- Alertas ----------
with aba_alert:
    mc = [m for m in periodo if m not in parciais]
    m1 = mc[-1] if mc else mes_ref
    m0 = lista_meses[lista_meses.index(m1) - 1] if lista_meses.index(m1) > 0 else None
    st.caption(f"Comparação entre meses completos: {rotulo(m0, parciais) if m0 else '—'} → {rotulo(m1, parciais)}. "
               f"Inatividade e \"nunca usou\" consideram a situação de hoje.")
    atual = rm[rm["MES"] == m1].set_index("CHAVE")
    antes = rm[rm["MES"] == m0].set_index("CHAVE") if m0 else atual.iloc[0:0]
    base_a = atual.join(antes[["VOLUME_5MOD", "VOLUME_TOTAL"]].add_suffix("_ANT"), how="left").reset_index()
    base_a["Aderência"] = aderencia_revenda(base_a)
    # passagens "descobertas": quantas passagens deixaram de ter os módulos — prioriza as revendas maiores
    base_a["Passagens descobertas"] = (base_a["PASSAGENS"] * (1 - base_a["Aderência"].clip(upper=100) / 100)).round()
    base_a["Variação"] = (base_a["VOLUME_5MOD"] / base_a["VOLUME_5MOD_ANT"] - 1) * 100
    cols_a = ["REVENDA", "GRUPO", "MONTADORA", "MARCA", "UF", "REGIONAL"]
    base_a["Registros ÷ (passagens × módulos)"] = (base_a["VOLUME_5MOD"] / (base_a["PASSAGENS"] * N_MOD) * 100
                                                    ).where(base_a["PASSAGENS"] > 0)
    extra_a = {"REVENDA": "Revenda", "GRUPO": "Grupo", "MONTADORA": "Montadora", "MARCA": "Marca", "REGIONAL": "Regional",
               "Registros ÷ (passagens × módulos)": st.column_config.NumberColumn(format="%.0f%%"),
               "VOLUME_5MOD_ANT": st.column_config.NumberColumn(f"Volume {rotulo(m0, parciais) if m0 else ''}", format="%d"),
               "VOLUME_5MOD": st.column_config.NumberColumn(f"Volume {rotulo(m1, parciais)}", format="%d"),
               "Variação": st.column_config.NumberColumn(format="%+.0f%%"),
               "Aderência": st.column_config.NumberColumn(format="%.0f%%"),
               "PASSAGENS": st.column_config.NumberColumn("Passagens", format="%d"),
               "DATA_ULTIMO_ATENDIMENTO": st.column_config.DateColumn("Último atendimento", format="DD/MM/YYYY"),
               "DIAS_SEM_USO": st.column_config.NumberColumn("Dias sem uso", format="%d"),
               "Passagens descobertas": st.column_config.NumberColumn(format="%d")}
    alertas = {
        "Deixou de usar": (base_a[(base_a["VOLUME_TOTAL_ANT"] > 0) & (base_a["VOLUME_TOTAL"] == 0)],
                           cols_a + ["VOLUME_5MOD_ANT", "DATA_ULTIMO_ATENDIMENTO"]),
        f"Queda de {QUEDA_FORTE:.0%} ou mais no volume": (
            base_a[(base_a["VOLUME_5MOD_ANT"] >= VOLUME_MIN_QUEDA) & (base_a["VOLUME_5MOD"] > 0)
                   & (base_a["Variação"] <= -QUEDA_FORTE * 100)].sort_values("Variação"),
            cols_a + ["VOLUME_5MOD_ANT", "VOLUME_5MOD", "Variação"]),
        f"Aderência abaixo de {META_ADERENCIA:.0%} (homologadas)": (
            base_a[base_a["Aderência"] < META_ADERENCIA * 100].sort_values("Passagens descobertas", ascending=False),
            cols_a + ["PASSAGENS", "VOLUME_5MOD", "Aderência", "Passagens descobertas"]),
        "Usa a ferramenta, mas sem passagens no DMS (homologadas)": (
            base_a[base_a["HOMOLOGADA"] & (base_a["VOLUME_TOTAL"] > 0) & (base_a["PASSAGENS"] == 0)],
            cols_a + ["VOLUME_5MOD"]),
        f"Sem atendimento há {DIAS_INATIVA}+ dias": (
            rev[(rev["ATIVA"] == "Sim") & (rev["DIAS_SEM_USO"] >= DIAS_INATIVA)].sort_values("DIAS_SEM_USO"),
            cols_a + ["DATA_ULTIMO_ATENDIMENTO", "DIAS_SEM_USO"]),
        "Ativas que nunca usaram": (
            rev[(rev["ATIVA"] == "Sim") & rev["DATA_PRIMEIRO_ATENDIMENTO"].isna()], cols_a),
        "Registros acima das passagens: conferir a carga do DMS (homologadas)": (
            base_a[base_a["HOMOLOGADA"] & (base_a["PASSAGENS"] > 0) & (base_a["VOLUME_5MOD"] > base_a["PASSAGENS"] * N_MOD)]
            .sort_values("Registros ÷ (passagens × módulos)", ascending=False),
            cols_a + ["PASSAGENS", "VOLUME_5MOD", "Registros ÷ (passagens × módulos)", "Aderência"]),
    }
    kpis([dict(t=t, v=num(len(df)), c=ALERTA if i < 2 else AZUL_ESCURO)
          for i, (t, (df, _)) in enumerate(list(alertas.items())[:5])])
    for i, (titulo, (df, cols)) in enumerate(alertas.items()):
        with st.expander(f"{titulo}: {num(len(df))}"):
            lista(df, cols, f"l_alerta_{i}", altura=420, extra=extra_a)

# ---------- Revendas ----------
with aba_lista:
    tab = rk[["REVENDA", "GRUPO", "MONTADORA", "MARCA", "CIDADE", "UF", "REGIAO", "REGIONAL", "GESTOR", "ATIVA", "PASSAGENS",
              "VOLUME_5MOD", "Aderência", "AMPLITUDE", "OS_MOBATO", "OS_DMS", "DATA_PRIMEIRO_ATENDIMENTO",
              "DATA_ULTIMO_ATENDIMENTO", "DIAS_SEM_USO", "CHAVE"]]
    with card("lista", f"Revendas do filtro em {rotulo(mes_ref, parciais)}", f"{num(len(tab))} revendas"):
        lista(tab.sort_values("REVENDA"), tab.columns.tolist(), "l_todas", altura=560,
              extra={"Aderência": COL_PCT_BARRA,
                     "DATA_PRIMEIRO_ATENDIMENTO": st.column_config.DateColumn("1º atendimento", format="DD/MM/YYYY"),
                     "DATA_ULTIMO_ATENDIMENTO": st.column_config.DateColumn("Último atendimento", format="DD/MM/YYYY")})
        csv = tab.to_csv(index=False, sep=";", decimal=",", date_format="%d/%m/%Y")
        st.download_button("Baixar CSV", csv.encode("utf-8-sig"), f"uso_{mes_ref}.csv", "text/csv")


# ---------- Relatório PDF ----------
with aba_pdf:
    with card("pdf", "Relatório em PDF",
              f"Usa o período ({rotulo(periodo[0], parciais)} a {rotulo(periodo[-1], parciais)}) e todos os filtros "
              "da barra lateral. Não traz regional, gestor, alertas internos nem valores ainda em validação"):
        nomes_sel = lambda col: sorted(rev[col].dropna().unique())  # noqa: E731
        if selecoes.get("CHAVE"):
            padrao = ", ".join(nomes_sel("REVENDA")[:3]) + ("…" if len(selecoes["CHAVE"]) > 3 else "")
        elif selecoes.get("GRUPO"):
            padrao = ", ".join(selecoes["GRUPO"])
        elif selecoes.get("MONTADORA") or selecoes.get("MARCA"):
            padrao = ", ".join(selecoes.get("MONTADORA") or selecoes.get("MARCA"))
        else:
            padrao = "Todas as revendas"
        titulo_pdf = st.text_input("Título do relatório", value=padrao, max_chars=80,
                                   help="Aparece na capa e no rodapé. Ex.: o nome da montadora ou do grupo.")
        c1, c2, c3 = st.columns(3)
        modo_rev = c1.selectbox("Tabela de revendas", ["Todas", "30 com mais passagens", "Não incluir"])
        inc_comp = c2.checkbox("Incluir orçamento complementar", value=False,
                               help="Ainda em validação. Entram só quantidade, taxa de aprovação e valor aprovado.")
        inc_ent = c3.checkbox("Incluir entrega impecável", value=False,
                              help="Ainda em validação. Checklists de entrega das marcas Stellantis.")
        rotulos_filtro = {"MONTADORA": "Montadora", "MARCA": "Marca", "REGIAO": "Região", "REGIONAL": "Regional",
                          "UF": "UF", "GRUPO": "Grupo"}
        partes = [f"{r}: {', '.join(map(str, selecoes[c]))}" for c, r in rotulos_filtro.items() if selecoes.get(c)]
        if selecoes.get("CHAVE"):
            partes.append(f"Revendas: {', '.join(nomes_sel('REVENDA'))}")
        filtros_txt = (" · ".join(partes) or "Todas as revendas") + (" · só revendas ativas" if so_ativas else "")
        st.caption("Filtros que entram na capa: " + filtros_txt)

        chave_pdf = (titulo_pdf, tuple(periodo), hash(tuple(sorted(rev["CHAVE"]))), modo_rev, inc_comp, inc_ent)
        if st.button("Gerar PDF", type="primary"):
            n = len(periodo)
            i0 = lista_meses.index(periodo[0])
            periodo_ant = lista_meses[i0 - n:i0] if i0 >= n else []
            uso_pdf = D["uso"][D["uso"]["CHAVE"].isin(rev["CHAVE"]) & D["uso"]["MES"].isin(periodo)
                               & D["uso"]["MODULO"].isin(D["mod_ader"])]
            comp_pdf = ent_pdf = None
            if inc_comp and not D["comp"].empty:
                comp_pdf = D["comp"][D["comp"]["CHAVE"].isin(rev["CHAVE"]) & D["comp"]["MES"].isin(periodo)]
            if inc_ent and not D["ent"].empty:
                ent_pdf = D["ent"][D["ent"]["CHAVE"].isin(rev["CHAVE"]) & D["ent"]["MES"].isin(periodo)]
            with st.spinner("Montando o relatório…"):
                st.session_state.pdf_uso = (chave_pdf, relatorio_uso.gerar_pdf(
                    rm_per, rm[rm["MES"].isin(periodo_ant)] if periodo_ant else None, uso_pdf,
                    n_revendas=len(rev), n_revendas_ant=len(rev), mod_ader=D["mod_ader"], periodo=periodo,
                    parciais=parciais, titulo=titulo_pdf or "Uso da ferramenta", filtros=filtros_txt,
                    gerado_em=agora(), logo=LOGO,
                    revendas_top={"Todas": 0, "30 com mais passagens": 30, "Não incluir": None}[modo_rev],
                    comp=comp_pdf, ent=ent_pdf))
        if st.session_state.get("pdf_uso", (None,))[0] == chave_pdf:
            nome = "".join(ch if ch.isalnum() else "_" for ch in (titulo_pdf or "uso")).strip("_")
            st.download_button("Baixar PDF", st.session_state.pdf_uso[1], type="primary", mime="application/pdf",
                               file_name=f"Uso_{nome}_{periodo[0]}_{periodo[-1]}.pdf")
