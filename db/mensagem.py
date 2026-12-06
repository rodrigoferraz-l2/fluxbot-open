"""
Geração da mensagem mensal de repasse para o médico.
"""
from db.analytics_links import competencia_rota
import os
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(__file__))
from constants import FATOR_SPLIT_MR, ALIQUOTA_IMPOSTO

MESES_PT = {
    1: "janeiro", 2: "fevereiro", 3: "março",    4: "abril",
    5: "maio",    6: "junho",     7: "julho",     8: "agosto",
    9: "setembro",10: "outubro",  11: "novembro", 12: "dezembro",
}


def _brl(valor: float) -> str:
    """Formata valor em reais no padrão brasileiro."""
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _tratamento(medico: dict) -> str:
    """Retorna 'Dr.' ou 'Dra.' conforme o campo 'sexo' (M/F). Default 'Dr.'"""
    return "Dra." if (medico.get("sexo") or "M").upper() == "F" else "Dr."


def _mes_pagamento(competencia: str) -> str:
    """Retorna o mês em que o repasse é pago (competência + 3 meses), por extenso."""
    ano, mes = map(int, competencia.split("-"))
    mes_pago = mes + 3
    ano_pago = ano + (1 if mes_pago > 12 else 0)
    mes_pago = mes_pago - 12 if mes_pago > 12 else mes_pago
    return f"{MESES_PT[mes_pago]}/{ano_pago}"


def _variacao_linha(variacao_pct: Optional[float], liquido_anterior: Optional[float] = None) -> str:
    if variacao_pct is None:
        return "📈 Variação vs mês anterior: sem dados anteriores"
    sinal = "+" if variacao_pct >= 0 else ""
    seta  = "↑" if variacao_pct >= 0 else "↓"
    ant   = f" ({_brl(liquido_anterior)})" if liquido_anterior is not None else ""
    return f"📈 Variação vs mês anterior: {sinal}{variacao_pct:.1f}% {seta}{ant}"


def _alerta_linha(variacao_pct: Optional[float], vlr_liquido: float = 0) -> str:
    if variacao_pct is None or variacao_pct >= -20:
        return ""
    return f"⚠️  Atenção: queda acima de 20% em relação ao mês anterior.\n"


def _alerta_liquido_negativo(repasse: dict) -> str:
    """Retorna bloco de alerta quando vlr_liquido < 0, string vazia caso contrário."""
    if (repasse.get("vlr_liquido") or 0) < 0:
        return (
            f"⚠️ *Atenção*: seu líquido deste mês ficou negativo.\n"
            f"Isso significa que os descontos (rateio + imposto + glosa) superaram sua receita.\n"
            f"Qualquer dúvida, procure a gestão.\n"
            f"\n"
        )
    return ""


def formatar_mensagem(
    medico: dict,
    repasse: dict,
    melhor_mes: Optional[dict] = None,
    acumulado_ano: Optional[float] = None,
    liquido_anterior: Optional[float] = None,
) -> str:
    """
    Parâmetros
    ----------
    medico           : linha da tabela medicos
    repasse          : linha da tabela repasses
    melhor_mes       : {'competencia': 'YYYY-MM', 'vlr_liquido': float} ou None
    acumulado_ano    : soma de vlr_liquido no ano corrente, ou None
    liquido_anterior : vlr_liquido do mês anterior, para exibir na linha de variação
    """
    ano_ref, mes_ref   = map(int, repasse["mes_referencia"].split("-"))
    ano_comp, mes_comp = map(int, repasse["competencia"].split("-"))
    mes_ref_str  = f"{MESES_PT[mes_ref]}/{ano_ref}"
    comp_str     = f"{MESES_PT[mes_comp]}/{ano_comp}"
    label_pgto   = _mes_pagamento(repasse["competencia"])

    nome_curto   = medico["nome"].title()

    variacao     = repasse.get("variacao_pct")
    link         = medico.get("link_powerbi")
    # Deep-link do FluxBoard pro repasse desta competência (rota usa YYYY-MM-01).
    # Ponte bot→app: o médico abre o relatório completo no painel novo.
    fluxboard    = f"https://fluxboard.example.com/medico/repasse/{competencia_rota(repasse['competencia'])}"

    linha_var   = _variacao_linha(variacao, liquido_anterior)
    linha_alert = _alerta_linha(variacao, repasse.get("vlr_liquido") or 0)

    # --- Participação por categoria ---
    bruto = repasse.get("vlr_bruto") or 0
    if bruto > 0:
        pct_prod  = (repasse.get("vlr_produtividade", 0) / FATOR_SPLIT_MR) / bruto * 100
        pct_cir   = repasse.get("vlr_cirurgia", 0) / bruto * 100
        pct_cons  = repasse.get("vlr_consulta",  0) / bruto * 100
        linha_part = (
            f"  • Produtividade: {pct_prod:.1f}%\n"
            f"  • Cirurgias: {pct_cir:.1f}%\n"
            f"  • Consultas: {pct_cons:.1f}%"
        )
    else:
        linha_part = "  • Sem dados de participação"

    # --- Ticket médio ---
    num_proc = repasse.get("num_procedimentos") or 0
    if num_proc > 0:
        ticket = (repasse.get("vlr_bruto") or 0) / num_proc
        linha_ticket = f"🎟️ *Bruto médio por registro:* {_brl(ticket)} ({num_proc} registros no consolidado)"
    else:
        linha_ticket = f"🎟️ *Bruto médio por registro:* — ({num_proc} registros no consolidado)"

    # --- Melhor mês histórico ---
    if melhor_mes:
        mm_ano, mm_mes = map(int, melhor_mes["competencia"].split("-"))
        mm_str = f"{MESES_PT[mm_mes]}/{mm_ano}"
        linha_melhor = f"🥇 *Melhor mês histórico:* {_brl(melhor_mes['vlr_liquido'])} ({mm_str})"
    else:
        linha_melhor = ""

    # --- Acumulado do ano ---
    # ano_ref = ano de PAGAMENTO (mes_referencia); bate com _acumulado_ano e com
    # "quanto recebi em {ano}", que também usam ano de pagamento.
    if acumulado_ano is not None:
        linha_acum = f"📅 *Acumulado {ano_ref}:* {_brl(acumulado_ano)}"
    else:
        linha_acum = ""

    extras = "\n".join(filter(None, [linha_melhor, linha_acum]))

    alerta_negativo = _alerta_liquido_negativo(repasse)

    # Linha de contexto rápido: variação + distância do recorde
    contexto_parts = []
    if variacao is not None:
        sinal = "+" if variacao >= 0 else ""
        seta = "↑" if variacao >= 0 else "↓"
        mes_comp_ant = mes_comp - 1 if mes_comp > 1 else 12
        contexto_parts.append(f"{sinal}{variacao:.1f}% {seta} vs {MESES_PT[mes_comp_ant].capitalize()[:3]}")
    if (melhor_mes and melhor_mes.get("vlr_liquido") and melhor_mes["vlr_liquido"] > 0
            and (repasse.get("vlr_liquido") or 0) > 0):
        pct_rec = (repasse["vlr_liquido"] / melhor_mes["vlr_liquido"]) * 100
        contexto_parts.append(f"🥇 {pct_rec:.0f}% do seu recorde")
    linha_contexto = " · ".join(contexto_parts) if contexto_parts else ""

    msg = (
        alerta_negativo
        + f"Olá, {_tratamento(medico)} {nome_curto}! 👋\n"
        f"\n"
        f"💰 *Repasse de {comp_str} (pagamento de referência: {label_pgto}): {_brl(repasse['vlr_liquido'])}*\n"
        + (f"{linha_contexto}\n" if linha_contexto else "")
        + f"\n"
        f"─────────────────────\n"
        f"📊 *Bruto: {_brl(repasse['vlr_bruto'])}*\n"
        f"  ├─ Produtividade (MR): {_brl(repasse['vlr_produtividade'] / FATOR_SPLIT_MR)}\n"
        f"  ├─ Cirurgias: {_brl(repasse['vlr_cirurgia'])}\n"
        f"  └─ Consultas: {_brl(repasse['vlr_consulta'])}\n"
        f"\n"
        f"📉 Imposto (20%): {_brl(repasse['vlr_imposto'])}\n"
        + (f"📉 Rateio: {_brl(repasse['vlr_rateio'])}\n" if repasse.get('vlr_rateio', 0) > 0 else "")
        + (f"📉 Glosa: {_brl(repasse['vlr_glosa'])}\n" if repasse.get('vlr_glosa', 0) > 0 else "")
        + f"✅ *Líquido: {_brl(repasse['vlr_liquido'])}*\n"
        f"─────────────────────\n"
        f"\n"
        f"{linha_alert}"
        f"📂 *Participação:*\n"
        f"{linha_part}\n"
        f"\n"
        f"{linha_ticket}\n"
        + (f"\n{extras}\n" if extras else "")
        + f"\n"
        f"📊 *Painel completo:* {fluxboard}\n"
        + (f"📈 Power BI: {link}\n" if link else "")
        + f"\n"
        f"_Clínica Exemplo_"
    )
    return msg


def formatar_apresentacao(medico: dict) -> str:
    """
    Mensagem de boas-vindas one-shot — enviada apenas no primeiro disparo
    para um médico recém-cadastrado. Apresenta a Olívia e dá exemplos
    concretos do que ele pode perguntar.
    """
    primeiro_nome = medico["nome"].title().split()[0]
    return (
        f"Olá, {_tratamento(medico)} {primeiro_nome}! 👋\n"
        f"\n"
        f"Aqui é a *Olívia*, assistente financeira da Clínica Exemplo.\n"
        f"\n"
        f"A partir de agora você recebe todo mês o resumo do seu repasse "
        f"direto aqui no WhatsApp — bruto, líquido, glosa, ranking, ticket médio.\n"
        f"\n"
        f"E pode me chamar *a qualquer hora* pra consultar:\n"
        f"  📊 _\"qual meu repasse?\"_\n"
        f"  📅 _\"me manda fevereiro\"_\n"
        f"  🔪 _\"detalha as cirurgias de 2026\"_\n"
        f"  💸 _\"o que foi glosado?\"_\n"
        f"  🏥 _\"quais convênios mais pagaram?\"_\n"
        f"\n"
        f"Pergunta do jeito que preferir — entendo linguagem natural.\n"
        f"Quer ver tudo que sei fazer? Digite *menu*.\n"
        f"\n"
        f"A primeira mensagem com seu repasse vai chegar em instantes 👇\n"
        f"\n"
        f"_Clínica Exemplo_"
    )


if __name__ == "__main__":
    # Teste rápido com dados fictícios
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from schema import get_conn, init_db

    init_db()
    conn = get_conn()
    medicos  = conn.execute("SELECT * FROM medicos WHERE ativo = 1").fetchall()
    if not medicos:
        print("Banco vazio — rode seed_medicos.py primeiro.")
    else:
        for med in medicos:
            rep = conn.execute(
                "SELECT * FROM repasses WHERE crm = ? ORDER BY competencia DESC LIMIT 1",
                (med["crm"],)
            ).fetchone()
            if rep:
                crm = med["crm"]
                comp = rep["competencia"]
                ano_comp = int(comp.split("-")[0])

                melhor = conn.execute(
                    "SELECT competencia, vlr_liquido FROM repasses WHERE crm = ? ORDER BY vlr_liquido DESC LIMIT 1",
                    (crm,)
                ).fetchone()

                ano_ref = int(rep["mes_referencia"].split("-")[0])
                acum_row = conn.execute(
                    "SELECT SUM(vlr_liquido) as total FROM repasses WHERE crm = ? AND mes_referencia LIKE ?",
                    (crm, f"{ano_ref}-%")
                ).fetchone()

                melhor_mes   = dict(melhor) if melhor else None
                acumulado    = acum_row["total"] if acum_row else None

                print(formatar_mensagem(dict(med), dict(rep), melhor_mes, acumulado))
                print("\n" + "="*50 + "\n")
    conn.close()
