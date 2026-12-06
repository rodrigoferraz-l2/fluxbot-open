"""Public Board routes carry a period, never the doctor's identity or credentials."""
import re


def competencia_rota(competencia: str) -> str:
    if not isinstance(competencia, str) or not re.fullmatch(r'20\d{2}-(0[1-9]|1[0-2])', competencia):
        raise ValueError('Competência inválida')
    return f'{competencia}-01'


def link_analise(competencia: str, modo: str) -> str:
    if modo not in ('composicao', 'variacao'):
        raise ValueError('Modo de análise inválido')
    return f'https://fluxboard.example.com/medico/repasse/{competencia_rota(competencia)}?analise={modo}#analise'
