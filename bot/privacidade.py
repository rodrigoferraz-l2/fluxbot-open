"""Rotas cujos registros de conversa não devem persistir detalhes de pacientes."""
INTENTS_PRIVADOS = frozenset({
    "esclarecimento_financeiro", "dialogo_semantico", "pacientes_por_codigo", "faturamento_por_codigo", "buscar_paciente",
    "procedimentos_mes", "procedimentos_ano", "glosas_detalhadas",
})
REGISTRO_PACIENTES_PRIVADO = "[Consulta com dados de pacientes: conteúdo omitido]"


def registro_privado(intencao):
    if intencao in {"pacientes_por_codigo", "faturamento_por_codigo"}:
        from bot.procedimento_codigo import REGISTRO_PRIVADO
        return REGISTRO_PRIVADO
    return REGISTRO_PACIENTES_PRIVADO
