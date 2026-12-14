"""Relatório de uso da ferramenta em PDF (mesmo visual do relatório de chamados).

Feito para envio externo: não traz regional, gestor, alertas internos nem valores ainda não validados
(valor gerado e pendente do orçamento complementar).
"""
from __future__ import annotations

import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from fpdf import FPDF  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

AZUL, AZUL_ESCURO, CIANO, LIMA, LIMA_ESCURO = "#078CA9", "#056A80", "#53D1EC", "#C5DF16", "#8FA30E"
TINTA, TINTA_SUAVE, LINHA, CINZA, CINZA_BARRA, VERMELHO = "#1E2A32", "#5B6B75", "#D5DEE2", "#F2F2F2", "#C9D6DD", "#C0392B"
MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"]
_FONTES = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 9, "axes.edgecolor": LINHA,
                     "axes.labelcolor": TINTA_SUAVE, "xtick.color": TINTA_SUAVE, "ytick.color": TINTA_SUAVE})


# =============================================================================
# FORMATAÇÃO
# =============================================================================
def _num(n) -> str:
    return "—" if pd.isna(n) else f"{n:,.0f}".replace(",", ".")


def _pct(x) -> str:
    return "—" if pd.isna(x) else f"{x:.1%}".replace(".", ",")


def _dec(x, casas=2) -> str:
    return "—" if pd.isna(x) else f"{x:.{casas}f}".replace(".", ",")


def _reais(v) -> str:
    if pd.isna(v):
        return "—"
    for lim, suf in ((1e9, "bi"), (1e6, "mi"), (1e3, "mil")):
        if abs(v) >= lim:
            return f"R$ {v / lim:,.1f} {suf}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {v:,.0f}".replace(",", ".")


def _mes(mes: str, parciais: set) -> str:
    return f"{MESES[int(mes[5:7]) - 1]}/{mes[2:4]}" + ("*" if mes in parciais else "")


def _razao(a, b) -> float:
    return a / b if b else np.nan


def _rgb(hex_: str) -> tuple[int, int, int]:
    h = hex_.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _delta_qtd(a, b) -> str:
    if b is None or pd.isna(b) or not b:
        return ""
    return f"{(a / b - 1) * 100:+.0f}% vs. período anterior".replace(".", ",")


def _delta_pp(a, b) -> str:
    if pd.isna(a) or b is None or pd.isna(b):
        return ""
    return f"{(a - b) * 100:+.1f} p.p. vs. período anterior".replace(".", ",", 1)


# =============================================================================
# CÁLCULOS
# =============================================================================
def _homologadas(rm: pd.DataFrame) -> pd.DataFrame:
    return rm[rm["HOMOLOGADA"] & (rm["PASSAGENS"] > 0)]


def aderencia(rm: pd.DataFrame, n_mod: int) -> float:
    """Volume dos módulos limitado às passagens ÷ (passagens × módulos): nunca passa de 100%."""
    h = _homologadas(rm)
    return _razao(h["VOL_ADER"].sum(), h["PASSAGENS"].sum() * n_mod)


def _uso_limitado(uso: pd.DataFrame, rm: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Uso por módulo das homologadas com passagem, cada módulo limitado às passagens da revenda no mês."""
    h = _homologadas(rm)[["CHAVE", "MES", "PASSAGENS"]]
    u = uso.merge(h, on=["CHAVE", "MES"])
    u["QTD_BRUTO"] = u["QTD"]  # atendimentos com o módulo, sem limite (é a "quantidade de uso")
    u["QTD"] = np.minimum(u["QTD"], u["PASSAGENS"])
    return u, h


def modulos_por_mes(uso: pd.DataFrame, rm: pd.DataFrame, mod_ader: list, periodo: list,
                    quantidade: bool = False) -> pd.DataFrame:
    """% das passagens com cada módulo, por mês (linhas = módulos, colunas = meses).

    quantidade=True devolve, no mesmo formato, os atendimentos com o módulo (sem o limite das passagens).
    """
    u, h = _uso_limitado(uso, rm)
    coluna = "QTD_BRUTO" if quantidade else "QTD"
    num = (u.pivot_table(index="MODULO", columns="MES", values=coluna, aggfunc="sum")
           .reindex(index=mod_ader, columns=periodo).fillna(0))
    if quantidade:
        return num
    den = h.groupby("MES")["PASSAGENS"].sum().reindex(periodo)
    return num.div(den.where(den > 0), axis=1) * 100


def mapa_modulos(uso: pd.DataFrame, rm: pd.DataFrame, mod_ader: list) -> pd.DataFrame:
    """Por revenda (índice CHAVE): % das passagens com cada módulo, aderência e passagens."""
    u, h = _uso_limitado(uso, rm)
    den = h.groupby("CHAVE")["PASSAGENS"].sum()
    num = (u.pivot_table(index="CHAVE", columns="MODULO", values="QTD", aggfunc="sum")
           .reindex(index=den.index, columns=mod_ader).fillna(0))
    t = num.div(den, axis=0) * 100
    t["Aderência"] = t[mod_ader].mean(axis=1)
    t["PASSAGENS"] = den
    bruto = (u.pivot_table(index="CHAVE", columns="MODULO", values="QTD_BRUTO", aggfunc="sum")
             .reindex(index=den.index, columns=mod_ader).fillna(0))
    for m in mod_ader:
        t[f"QTD {m}"] = bruto[m]  # atendimentos com o módulo
    return t


def resumo(rm: pd.DataFrame, n_revendas: int, n_mod: int) -> dict:
    h = _homologadas(rm)
    return {
        "revendas_uso": rm.loc[rm["VOLUME_TOTAL"] > 0, "CHAVE"].nunique(),
        "revendas": n_revendas,
        "aderencia": aderencia(rm, n_mod),
        "passagens": rm["PASSAGENS"].sum(),
        "registros": rm["VOLUME_TOTAL"].sum(),
        "mod_passagem": _razao(h["VOL_ADER"].sum(), h["PASSAGENS"].sum()),
        "os_mobato_dms": _razao(rm["OS_MOBATO"].sum(), rm["OS_DMS"].sum()),
        "os_mobato": rm["OS_MOBATO"].sum(),
        "os_dms": rm["OS_DMS"].sum(),
    }


# =============================================================================
# GRÁFICOS (matplotlib: não precisa de navegador no servidor)
# =============================================================================
def _base_ax(largura=7.4, altura=2.6):
    fig, ax = plt.subplots(figsize=(largura, altura))
    for lado in ("top", "right", "left"):
        ax.spines[lado].set_visible(False)
    ax.grid(axis="y", color="#EDF1F3", linewidth=0.8)
    ax.set_axisbelow(True)
    ax.tick_params(axis="both", length=0)
    return fig, ax


def _png(fig) -> io.BytesIO:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=200, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    buf.seek(0)
    return buf


def _rotular_barras(ax, barras, fmt=_num, tamanho=7):
    if len(barras) > 12:  # com mais de 12 meses os rótulos se sobrepõem; o eixo Y basta
        return
    for b in barras:
        v = b.get_height()
        if v > 0:
            ax.annotate(fmt(v), (b.get_x() + b.get_width() / 2, b.get_y() + v), xytext=(0, 2),
                        textcoords="offset points", ha="center", va="bottom", fontsize=tamanho, color=TINTA)


def _girar_se_preciso(ax, n):
    if n > 12:
        plt.setp(ax.get_xticklabels(), rotation=45, ha="right")


def grafico_aderencia(rm: pd.DataFrame, periodo: list, parciais: set, n_mod: int) -> io.BytesIO:
    serie = [aderencia(rm[rm["MES"] == m], n_mod) * 100 for m in periodo]
    rot = [_mes(m, parciais) for m in periodo]
    fig, ax = _base_ax()
    ax.plot(rot, serie, marker="o", color=AZUL, linewidth=2.4, markersize=5)
    passo = 1 if len(rot) <= 12 else 3  # períodos longos: rótulo a cada 3 meses e no último
    for i, (xi, v) in enumerate(zip(rot, serie)):
        if not np.isnan(v) and (i % passo == 0 or i == len(rot) - 1):
            ax.annotate(f"{v:.0f}%", (xi, v), xytext=(0, 6), textcoords="offset points", ha="center",
                        fontsize=7.5, color=AZUL_ESCURO, fontweight="bold")
    ax.set_ylim(0, 105)
    ax.set_ylabel("Aderência (%)")
    _girar_se_preciso(ax, len(rot))
    return _png(fig)


def grafico_passagens(rm: pd.DataFrame, periodo: list, parciais: set) -> io.BytesIO:
    g = rm.groupby("MES")[["PASSAGENS", "OS_DMS", "OS_MOBATO"]].sum().reindex(periodo).fillna(0)
    x, w = np.arange(len(periodo)), 0.28
    fig, ax = _base_ax()
    for desloc, col, cor, nome in ((-w, "PASSAGENS", CINZA_BARRA, "Passagens no DMS"),
                                   (0, "OS_DMS", "#7FB8C7", "OS abertas no DMS"),
                                   (w, "OS_MOBATO", AZUL, "OS abertas via Mobato")):
        barras = ax.bar(x + desloc, g[col], w, color=cor, label=nome)
        if col != "PASSAGENS":  # passagens e OS do DMS têm alturas parecidas: rótulo só nas OS, para não encavalar
            _rotular_barras(ax, barras, tamanho=6)
    ax.set_xticks(x, [_mes(m, parciais) for m in periodo])
    ax.margins(y=0.15)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _num(v)))
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.12 if len(periodo) <= 12 else -0.25),
              ncols=3, fontsize=8)
    _girar_se_preciso(ax, len(periodo))
    return _png(fig)


def grafico_modulos(uso: pd.DataFrame, rm: pd.DataFrame, mod_ader: list) -> io.BytesIO:
    """% das passagens em que cada módulo foi usado (no máximo 1 registro por passagem), homologadas."""
    u, h = _uso_limitado(uso, rm)
    v = (u.groupby("MODULO")["QTD"].sum().reindex(mod_ader).fillna(0) / max(h["PASSAGENS"].sum(), 1) * 100)
    qtd = u.groupby("MODULO")["QTD_BRUTO"].sum().reindex(mod_ader).fillna(0)
    v, qtd = v.iloc[::-1], qtd.iloc[::-1]
    fig, ax = plt.subplots(figsize=(7.4, 0.38 * len(v) + 0.5))
    for lado in ("top", "right", "bottom"):
        ax.spines[lado].set_visible(False)
    ax.tick_params(length=0)
    ax.set_xticks([])
    ax.barh(v.index, [100] * len(v), color="#EDF1F3", height=0.62)
    barras = ax.barh(v.index, v.values, color=AZUL, height=0.62)
    for b, q in zip(barras, qtd.values):
        ax.annotate(f"{b.get_width():.0f}%  ·  {_num(q)} atendimentos", (b.get_width(), b.get_y() + b.get_height() / 2),
                    xytext=(3, 0), textcoords="offset points", va="center", fontsize=8, color=TINTA,
                    fontweight="bold")
    ax.set_xlim(0, 140)
    return _png(fig)


def _cor_calor(v: float) -> tuple[int, int, int]:
    """Branco (0%) até o azul (100%)."""
    if pd.isna(v):
        return (255, 255, 255)
    t = min(max(v / 100, 0), 1)
    base, fim = np.array([244, 247, 249]), np.array(_rgb(AZUL))
    return tuple(int(x) for x in base + (fim - base) * t)


def grafico_calor(tab: pd.DataFrame, parciais: set) -> io.BytesIO:
    """Heatmap módulos × meses em % das passagens."""
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("mobato", ["#F4F7F9", AZUL])
    n = tab.shape[1]
    fig, ax = plt.subplots(figsize=(7.4, 0.42 * len(tab) + 0.9))
    ax.imshow(tab.values.astype(float), cmap=cmap, vmin=0, vmax=100, aspect="auto")
    tamanho = 7 if n <= 12 else 5.5
    for i in range(tab.shape[0]):
        for j in range(n):
            v = tab.values[i, j]
            if not pd.isna(v):
                ax.text(j, i, f"{v:.0f}", ha="center", va="center", fontsize=tamanho,
                        color="white" if v >= 60 else TINTA)
    ax.set_yticks(range(len(tab)), tab.index)
    ax.set_xticks(range(n), [_mes(m, parciais) for m in tab.columns])
    ax.tick_params(length=0)
    for lado in ax.spines.values():
        lado.set_visible(False)
    _girar_se_preciso(ax, n)
    return _png(fig)


def grafico_empilhado(tabela: pd.DataFrame, periodo: list, parciais: set, cores: list, ylabel: str) -> io.BytesIO:
    tabela = tabela.reindex(periodo).fillna(0)
    rot = [_mes(m, parciais) for m in periodo]
    fig, ax = _base_ax()
    base = np.zeros(len(periodo))
    for i, col in enumerate(tabela.columns):
        ax.bar(rot, tabela[col].values, 0.6, bottom=base, color=cores[i % len(cores)], label=col)
        base += tabela[col].values
    for xi, v in zip(rot, base):
        if v > 0 and len(rot) <= 12:
            ax.annotate(_num(v), (xi, v), xytext=(0, 2), textcoords="offset points", ha="center", fontsize=7,
                        color=TINTA)
    ax.set_ylabel(ylabel)
    ax.margins(y=0.15)
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: _num(v)))
    ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.14 if len(periodo) <= 12 else -0.25),
              ncols=min(4, len(tabela.columns)), fontsize=7.5)
    _girar_se_preciso(ax, len(periodo))
    return _png(fig)


# =============================================================================
# PDF
# =============================================================================
class _PDF(FPDF):
    def __init__(self, rodape: str):
        super().__init__("P", "mm", "A4")
        self.rodape = rodape
        self.add_font("dv", "", str(_FONTES / "DejaVuSans.ttf"))
        self.add_font("dv", "B", str(_FONTES / "DejaVuSans-Bold.ttf"))
        self.set_auto_page_break(True, margin=16)
        self.set_margins(12, 12, 12)

    def footer(self):
        self.set_y(-11)
        self.set_font("dv", "", 7.5)
        self.set_text_color(*_rgb(TINTA_SUAVE))
        self.cell(0, 5, f"{self.rodape}   |   Página {self.page_no()} de {{nb}}", align="C")

    def secao(self, titulo: str, sub: str | None = None, altura_minima: float = 60):
        if self.get_y() + altura_minima > self.h - 18:
            self.add_page()
        self.ln(3)
        self.set_font("dv", "B", 12)
        self.set_text_color(*_rgb(TINTA))
        self.cell(0, 7, titulo, new_x="LMARGIN", new_y="NEXT")
        if sub:
            self.set_font("dv", "", 8)
            self.set_text_color(*_rgb(TINTA_SUAVE))
            self.multi_cell(0, 4, sub, new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def imagem(self, buf: io.BytesIO, largura: float = 186):
        self.image(buf, x=self.l_margin, w=largura)
        self.ln(2)

    def cartao(self, x, y, w, h, titulo, valor, detalhe, cor):
        self.set_fill_color(255, 255, 255)
        self.set_draw_color(*_rgb(LINHA))
        self.rect(x, y, w, h, style="DF")
        self.set_fill_color(*_rgb(cor))
        self.rect(x, y, 1.6, h, style="F")
        self.set_xy(x + 5, y + 3)
        self.set_font("dv", "", 7.5)
        self.set_text_color(*_rgb(TINTA_SUAVE))
        self.cell(w - 7, 4, titulo)
        self.set_xy(x + 5, y + 8.5)
        self.set_font("dv", "B", 15)
        self.set_text_color(*_rgb(TINTA))
        self.cell(w - 7, 7, valor)
        if detalhe:
            self.set_xy(x + 5, y + 17)
            self.set_font("dv", "", 7)
            self.set_text_color(*_rgb(TINTA_SUAVE))
            self.cell(w - 7, 4, self._caber(detalhe, w - 7))

    def cartoes(self, itens: list, por_linha: int = 3, h: float = 23, gap: float = 5):
        w = (186 - gap * (por_linha - 1)) / por_linha
        linhas = (len(itens) + por_linha - 1) // por_linha
        if self.get_y() + linhas * (h + gap) > self.h - 18:
            self.add_page()
        y0 = self.get_y() + 1
        for i, (t, v, d, cor) in enumerate(itens):
            self.cartao(12 + (i % por_linha) * (w + gap), y0 + (i // por_linha) * (h + gap), w, h, t, v, d, cor)
        self.set_y(y0 + linhas * (h + gap) - gap + 2)

    def _caber(self, texto: str, largura: float) -> str:
        if self.get_string_width(texto) <= largura:
            return texto
        while len(texto) > 1 and self.get_string_width(texto + "…") > largura:
            texto = texto[:-1]
        return texto + "…"

    def tabela(self, df: pd.DataFrame, larguras: list[float], alinhamentos: list[str]):
        def cabecalho():
            self.set_font("dv", "B", 7.5)
            self.set_fill_color(*_rgb(AZUL))
            self.set_text_color(255, 255, 255)
            for col, w, a in zip(df.columns, larguras, alinhamentos):
                self.cell(w, 7, self._caber(str(col), w - 2), fill=True, align=a)
            self.ln()
            self.set_font("dv", "", 7.5)
            self.set_text_color(*_rgb(TINTA))

        cabecalho()
        for i, (_, linha) in enumerate(df.iterrows()):
            if self.get_y() + 6 > self.page_break_trigger:
                self.add_page()
                cabecalho()
            self.set_fill_color(*(_rgb(CINZA) if i % 2 else (255, 255, 255)))
            for v, w, a in zip(linha, larguras, alinhamentos):
                self.cell(w, 6, self._caber(str(v), w - 2), fill=True, align=a)
            self.ln()


ABREV_MODULO = {"Checklist Recepção": "Recepção", "Orçamento/OS": "Orç./OS",
                "Checklist Oficina": "Oficina", "Qualidade": "Qualidade", "Entrega": "Entrega"}


def _tabela_calor(pdf: "_PDF", df: pd.DataFrame, larguras: list[float], alinhamentos: list[str],
                  cols_calor: list[str], qtds: pd.DataFrame | None = None) -> None:
    """Tabela em que as colunas de % têm a célula pintada do branco (0%) ao azul (100%).

    qtds: mesmas linhas, colunas com os nomes das colunas de %; quando existe, a célula mostra "qtd (pct%)".
    """
    def cabecalho():
        pdf.set_font("dv", "B", 7.5)
        pdf.set_fill_color(*_rgb(AZUL))
        pdf.set_text_color(255, 255, 255)
        for col, w, a in zip(df.columns, larguras, alinhamentos):
            pdf.cell(w, 7, pdf._caber(str(col), w - 2), fill=True, align=a)
        pdf.ln()
        pdf.set_font("dv", "", 7.5)

    cabecalho()
    for i, (_, linha) in enumerate(df.iterrows()):
        if pdf.get_y() + 6 > pdf.page_break_trigger:
            pdf.add_page()
            cabecalho()
        for col, w, a in zip(df.columns, larguras, alinhamentos):
            v = linha[col]
            if col in cols_calor:
                pdf.set_fill_color(*_cor_calor(v))
                pdf.set_text_color(*((255, 255, 255) if not pd.isna(v) and v >= 60 else _rgb(TINTA)))
                texto = "—" if pd.isna(v) else f"{v:.0f}%"
                if qtds is not None and col in qtds.columns and not pd.isna(v):
                    texto = f"{_num(qtds.iloc[i][col])} ({v:.0f}%)"
                pdf.set_font("dv", "", 6.5)
            else:
                pdf.set_fill_color(*(_rgb(CINZA) if i % 2 else (255, 255, 255)))
                pdf.set_text_color(*_rgb(TINTA))
                texto = str(v)
                pdf.set_font("dv", "", 7.5)
            pdf.cell(w, 6, pdf._caber(texto, w - 1), fill=True, align=a, border=0)
        pdf.ln()


def gerar_pdf(rm: pd.DataFrame, rm_ant: pd.DataFrame | None, uso: pd.DataFrame, n_revendas: int,
              n_revendas_ant: int, mod_ader: list, periodo: list, parciais: set, titulo: str, filtros: str,
              gerado_em: pd.Timestamp, logo: Path | None = None, revendas_top: int | None = None,
              comp: pd.DataFrame | None = None, ent: pd.DataFrame | None = None) -> bytes:
    """Monta o PDF.

    rm: revenda × mês do período (colunas do painel: PASSAGENS, VOL_ADER, VOLUME_TOTAL, OS_MOBATO, ...);
    rm_ant: o mesmo para o período anterior de mesma duração (None se não houver);
    uso: registros por módulo (CHAVE, MES, MODULO, QTD) dos módulos de aderência no período;
    revendas_top: None = sem tabela de revendas; 0 = todas; N = as N com mais passagens;
    comp / ent: orçamento complementar e entrega impecável do período (None = fora do relatório).
    """
    n_mod = len(mod_ader)
    r = resumo(rm, n_revendas, n_mod)
    a = resumo(rm_ant, n_revendas_ant, n_mod) if rm_ant is not None and not rm_ant.empty else {}
    tem_hom = not _homologadas(rm).empty
    nota_parcial = " * mês incompleto." if any(m in parciais for m in periodo) else ""

    pdf = _PDF(f"Uso da ferramenta — {titulo}, gerado em {gerado_em:%d/%m/%Y %H:%M}")
    pdf.add_page()

    # ---------- Capa ----------
    pdf.set_fill_color(*_rgb(AZUL))
    pdf.rect(0, 0, pdf.w, 40, style="F")
    pdf.set_fill_color(*_rgb(LIMA))
    pdf.rect(0, 40, pdf.w, 1.8, style="F")
    if logo and Path(logo).exists():
        pdf.image(str(logo), x=pdf.w - 12 - 22, y=9, h=22)
    pdf.set_xy(12, 9)
    pdf.set_font("dv", "B", 18)
    pdf.set_text_color(255, 255, 255)
    pdf.cell(0, 9, "Relatório de uso da ferramenta", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("dv", "B", 12)
    pdf.cell(150, 7, pdf._caber(titulo, 150), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("dv", "", 9)
    pdf.cell(0, 6, f"Período: {_mes(periodo[0], parciais)} a {_mes(periodo[-1], parciais)}",
             new_x="LMARGIN", new_y="NEXT")
    pdf.set_xy(12, 45)
    pdf.set_font("dv", "", 7.5)
    pdf.set_text_color(*_rgb(TINTA_SUAVE))
    pdf.multi_cell(0, 4, filtros, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)

    # ---------- Indicadores ----------
    pdf.cartoes([
        ("Revendas usando a ferramenta", f"{_num(r['revendas_uso'])} de {_num(r['revendas'])}",
         "com algum registro no período", AZUL),
        ("Aderência", _pct(r["aderencia"]) if tem_hom else "—",
         _delta_pp(r["aderencia"], a.get("aderencia")) if tem_hom else "marca sem aderência calculada", LIMA_ESCURO),
        ("Módulos por passagem", f"{_dec(r['mod_passagem'])} de {n_mod}" if tem_hom else "—",
         "média por passagem", CIANO),
        ("Passagens no DMS", _num(r["passagens"]), _delta_qtd(r["passagens"], a.get("passagens")), AZUL_ESCURO),
        ("Registros na ferramenta", _num(r["registros"]), _delta_qtd(r["registros"], a.get("registros")), AZUL),
        ("OS via Mobato ÷ OS do DMS", _pct(r["os_mobato_dms"]),
         f"{_num(r['os_mobato'])} de {_num(r['os_dms'])} OS abertas no DMS", LIMA_ESCURO),
    ])

    # ---------- Gráficos ----------
    if tem_hom:
        pdf.secao("Aderência por mês", f"Uso dos {n_mod} módulos ({', '.join(mod_ader)}) em relação às passagens "
                  f"do DMS. 100% = os {n_mod} módulos usados em todas as passagens." + nota_parcial, altura_minima=78)
        pdf.imagem(grafico_aderencia(rm, periodo, parciais, n_mod))
        pdf.secao("Uso de cada módulo", "Percentual das passagens do período em que cada módulo foi usado.",
                  altura_minima=55)
        pdf.imagem(grafico_modulos(uso, rm, mod_ader))
        pdf.secao("Uso de cada módulo por mês", "Percentual das passagens de cada mês em que o módulo foi usado."
                  + nota_parcial, altura_minima=60)
        pdf.imagem(grafico_calor(modulos_por_mes(uso, rm, mod_ader, periodo), parciais))
    pdf.secao("Passagens e OS por mês", "Veículos que passaram pela oficina (passagens), OS abertas no DMS e, "
              "dessas, quantas foram abertas pela ferramenta." + nota_parcial, altura_minima=78)
    pdf.imagem(grafico_passagens(rm, periodo, parciais))

    # ---------- Revendas ----------
    if revendas_top is not None:
        g = rm.groupby(["CHAVE", "REVENDA", "CIDADE", "UF", "MARCA"], dropna=False)
        t = g[["PASSAGENS", "VOLUME_TOTAL", "OS_MOBATO", "OS_DMS"]].sum()
        h = _homologadas(rm).groupby(["CHAVE", "REVENDA", "CIDADE", "UF", "MARCA"], dropna=False)
        t["ader"] = (h["VOL_ADER"].sum() / (h["PASSAGENS"].sum() * n_mod)).reindex(t.index)
        t["modp"] = (h["VOL_ADER"].sum() / h["PASSAGENS"].sum()).reindex(t.index)
        t = t.reset_index().sort_values(["PASSAGENS", "VOLUME_TOTAL"], ascending=False)
        if revendas_top:
            t = t.head(revendas_top)
        tab = pd.DataFrame({
            "Revenda": t["REVENDA"], "UF": t["UF"], "Marca": t["MARCA"],
            "Passagens": t["PASSAGENS"].map(_num), "Aderência": t["ader"].map(_pct),
            "Mód./pass.": t["modp"].map(_dec),
            "OS DMS": t["OS_DMS"].map(_num), "OS Mobato": t["OS_MOBATO"].map(_num),
            "Mobato ÷ DMS": [_pct(_razao(m, d)) for m, d in zip(t["OS_MOBATO"], t["OS_DMS"])],
        })
        sub = (f"As {revendas_top} revendas com mais passagens no período." if revendas_top
               else f"{_num(len(tab))} revendas, das que têm mais passagens para as que têm menos.")
        pdf.secao("Revendas", sub + " Marcas sem aderência calculada aparecem com \"—\".", altura_minima=60)
        pdf.tabela(tab, [43, 9, 20, 18, 17, 19, 16, 19, 25], ["L", "L", "L", "R", "R", "R", "R", "R", "R"])

        if tem_hom:
            mapa = mapa_modulos(uso, rm, mod_ader)
            nomes = rm.drop_duplicates("CHAVE").set_index("CHAVE")["REVENDA"]
            mapa = mapa.sort_values("PASSAGENS", ascending=False)
            if revendas_top:
                mapa = mapa.head(revendas_top)
            tab_m = pd.DataFrame({"Revenda": mapa.index.map(nomes), "Passagens": mapa["PASSAGENS"].map(_num)})
            qtd_m = pd.DataFrame({ABREV_MODULO.get(m, m): mapa[f"QTD {m}"].values for m in mod_ader})
            for m in mod_ader:
                tab_m[ABREV_MODULO.get(m, m)] = mapa[m].values
            tab_m["Aderência"] = mapa["Aderência"].values
            cols_calor = [ABREV_MODULO.get(m, m) for m in mod_ader] + ["Aderência"]
            largura_mod = (186 - 50 - 18) / len(cols_calor)
            pdf.secao("Mapa de uso por módulo nas revendas", "Percentual das passagens do período em que cada "
                      "módulo foi usado (um por atendimento); o número antes do % é a quantidade de atendimentos com o módulo. "
                      "Recepção e Oficina = checklists; Orç./OS = orçamento ou abertura "
                      "de OS. Quanto mais escuro, maior o uso. Só marcas homologadas.",
                      altura_minima=60)
            _tabela_calor(pdf, tab_m.reset_index(drop=True), [50, 18] + [largura_mod] * len(cols_calor),
                          ["L", "R"] + ["C"] * len(cols_calor), cols_calor, qtds=qtd_m)

    # ---------- Orçamento complementar ----------
    if comp is not None and not comp.empty:
        tot = comp.sum(numeric_only=True)
        decididos = tot["QTD_OC_APROVADO"] + tot["QTD_OC_REPROVADO"]
        pdf.secao("Orçamento complementar", "Orçamentos adicionais oferecidos ao cliente durante o serviço. "
                  "Taxa de aprovação sobre os já decididos (aprovados + reprovados). Valores com desconto.",
                  altura_minima=110)
        pdf.cartoes([
            ("Orçamentos complementares", _num(tot["QTD_OC"]), f"{_num(tot['QTD_OC_PENDENTE'])} sem decisão", AZUL),
            ("Taxa de aprovação", _pct(_razao(tot["QTD_OC_APROVADO"], decididos)),
             f"{_num(tot['QTD_OC_APROVADO'])} aprovados", LIMA_ESCURO),
            ("Valor aprovado", _reais(tot["PECA_APROVADO"] + tot["SERVICO_APROVADO"]),
             f"peças {_reais(tot['PECA_APROVADO'])} · serviços {_reais(tot['SERVICO_APROVADO'])}", CIANO),
        ])
        q = comp.groupby("MES")[["QTD_OC_APROVADO", "QTD_OC_REPROVADO", "QTD_OC_PENDENTE"]].sum()
        q.columns = ["Aprovados", "Reprovados", "Sem decisão"]
        pdf.imagem(grafico_empilhado(q, periodo, parciais, [LIMA, VERMELHO, CINZA_BARRA], "Orçamentos"))

    # ---------- Entrega impecável ----------
    if ent is not None and not ent.empty:
        pdf.secao("Entrega impecável", f"{_num(ent['QTD'].sum())} checklists de entrega de veículo novo "
                  f"(departamento VE) em {_num(ent['CHAVE'].nunique())} revendas, por categoria.", altura_minima=105)
        pe = ent.pivot_table(index="MES", columns="CATEGORIA", values="QTD", aggfunc="sum").fillna(0)
        pe = pe[pe.sum().sort_values(ascending=False).index]
        if pe.shape[1] > 6:  # categorias menores juntas, para a legenda caber
            pe = pd.concat([pe.iloc[:, :5], pe.iloc[:, 5:].sum(axis=1).rename("Outras")], axis=1)
        pdf.imagem(grafico_empilhado(pe, periodo, parciais, [AZUL, CIANO, LIMA, LIMA_ESCURO, AZUL_ESCURO, CINZA_BARRA],
                                     "Checklists"))

    # ---------- Notas ----------
    pdf.secao("Como ler este relatório", altura_minima=35)
    pdf.set_font("dv", "", 7.5)
    pdf.set_text_color(*_rgb(TINTA_SUAVE))
    pdf.multi_cell(0, 4, (
        f"Passagem = veículo distinto (chassi) com OS no DMS no mês. Cada módulo conta uma vez por atendimento "
        f"(um checklist, um orçamento, uma entrega), e no máximo uma vez por passagem. Aderência = soma dos "
        f"{n_mod} módulos ({', '.join(mod_ader)}) dividida por passagens × {n_mod}, por isso vai de 0% a 100%. "
        "A aderência é calculada só para as marcas homologadas. "
        "Registros na ferramenta = total de checklists, orçamentos e execuções. OS DMS = OS abertas no sistema "
        "da revenda; OS Mobato = quantas delas foram abertas pela ferramenta. "
        "Os percentuais do período ponderam cada revenda pelo número de passagens. "
        "Mês marcado com * ainda está em andamento."
    ))
    return bytes(pdf.output())
