"""Sugestões follow-up automáticas anexadas ao final de respostas do bot.

Mapping puro intent -> [perguntas relacionadas]. Sem inferência sofisticada
nesta versão: o objetivo é discoverability passiva — médico aprende quais
perguntas pode fazer ao ver as sugestões ao fim de cada resposta.
"""
from __future__ import annotations

# Intent -> sugestões em ordem de relevância. Exibimos apenas a primeira para manter a resposta curta.
_MAPA: dict[str, tuple[str, ...]] = {
    "ultimo_mes": (
        "Top procedimentos desse mês",
        "Como foi o mês anterior?",
    ),
    "mes_especifico": (
        "Top procedimentos desse mês",
        "Comparar com o mês anterior",
    ),
    "melhor_mes": (
        "Acumulado do ano",
        "Top convênios do ano",
    ),
    "acumulado_ano": (
        "Meu melhor mês do ano",
        "Meses com glosa",
    ),
    "acumulado_historico": (
        "Melhor mês de todos",
        "Top procedimentos no total",
    ),
    "top_procedimentos": (
        "Convênio que mais paga",
        "Acumulado do ano",
    ),
    "top_convenios": (
        "Top procedimentos",
        "Meses com glosa",
    ),
    "meses_glosa": (
        "Detalhe das glosas",
        "Acumulado líquido do ano",
    ),
    "glosas_detalhadas": (
        "Outros meses com glosa",
        "Top convênios do mês",
    ),
    "procedimentos_ano": (
        "Top convênios do ano",
        "Meu melhor mês",
    ),
    "comparar_meses": (
        "Top procedimentos do mês mais recente",
        "Acumulado do ano",
    ),
    "buscar_paciente": (
        "Top procedimentos do mês",
        "Procedimentos do ano",
    ),
    "campo_isolado": (
        "Resposta completa do mês",
        "Comparar com o mês anterior",
    ),
    "procedimentos_mes": (
        "Top convênios desse mês",
        "Repasse desse mês",
    ),
}


def sugestoes_para(intent_name: str) -> str:
    """Retorna bloco formatado de sugestões ou string vazia.

    Não anexa sugestões quando intent não tem mapeamento ou é
    conversacional/sistêmico (saudação, ajuda, opt_out, etc).
    """
    sugs = _MAPA.get(intent_name)
    if not sugs:
        return ""
    linhas = "\n".join(f"• {s}" for s in sugs[:1])
    return f"─────\n💡 Você também pode perguntar:\n{linhas}"
