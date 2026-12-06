"""Contrato de saída de analytics v1, sem transporte ou identidade pessoal."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Operacao = Literal['composicao', 'variacao', 'cobertura', 'periodo']
Disponibilidade = Literal['disponivel', 'ausente', 'divergente', 'invalido',
                         'base_ausente', 'base_divergente', 'base_incompativel']
Reconciliacao = Literal['conferida', 'nao_avaliada', 'divergente', 'invalida']

CODIGOS_COMPONENTES = {
    'Produtividade (parcela do médico)': 'produtividade_medico',
    'Cirurgias': 'cirurgias', 'Consultas': 'consultas', 'Impostos': 'impostos',
    'Rateio': 'rateio', 'Glosas': 'glosas',
    'Arredondamento do bruto': 'arredondamento_bruto',
    'Arredondamento do líquido': 'arredondamento_liquido',
}


@dataclass(frozen=True)
class ValoresRepasse:
    competencia: str
    pagamento_referencia: str | None
    bruto: Decimal
    liquido: Decimal
    componentes: tuple[tuple[str, Decimal], ...]

    def to_dict(self) -> dict:
        return {
            'competencia': self.competencia,
            'pagamento_referencia': self.pagamento_referencia,
            'bruto': format(self.bruto, '.2f'),
            'liquido': format(self.liquido, '.2f'),
            'componentes': [
                {'id': CODIGOS_COMPONENTES[nome], 'rotulo': nome,
                 'valor': format(valor, '.2f')}
                for nome, valor in self.componentes
            ],
        }


@dataclass(frozen=True)
class ResultadoAnalise:
    operacao: Operacao
    disponibilidade: Disponibilidade
    competencia: str | None = None
    pagamento_referencia: str | None = None
    reconciliacao: Reconciliacao = 'nao_avaliada'
    atual: ValoresRepasse | None = None
    base: ValoresRepasse | None = None
    competencia_base: str | None = None
    delta: Decimal | None = None
    quantidade_registros: int | None = None
    avisos: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        """Valores monetários são strings decimais; ausência nunca vira zero."""
        return {
            'versao_contrato': 1,
            'metrica': 'repasse_liquido',
            'versao_metrica': 'tope-legado-v1',
            'moeda': 'BRL',
            'operacao': self.operacao,
            'disponibilidade': self.disponibilidade,
            'competencia': self.competencia,
            'pagamento_referencia': self.pagamento_referencia,
            'reconciliacao': self.reconciliacao,
            'atual': self.atual.to_dict() if self.atual else None,
            'base': self.base.to_dict() if self.base else None,
            'competencia_base': self.competencia_base,
            'delta': format(self.delta, '.2f') if self.delta is not None else None,
            'quantidade_registros': self.quantidade_registros,
            'avisos': list(self.avisos),
        }
