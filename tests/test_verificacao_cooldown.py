"""Cooldown da verificação de identidade (item R).

O RUNBOOK.md:204 declara "Após 3 tentativas erradas: bloqueia por 15min".
Antes deste conserto não havia bloqueio: ao esgotar as tentativas o código
apagava a pendência, e a mensagem seguinte abria uma rodada nova com o
contador zerado — rodadas ilimitadas de 3 palpites nos últimos 4 dígitos do
telefone de um médico, num caminho (LID) que retorna antes do rate limit.
"""
import os
import sys
import sqlite3
import pytest
from datetime import datetime, timedelta


@pytest.fixture
def db_estado(monkeypatch, tmp_path):
    db_path = tmp_path / "estado.db"
    db_dir = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "db"))
    if db_dir not in sys.path:
        sys.path.insert(0, db_dir)
    import schema as schema_mod
    monkeypatch.setattr(schema_mod, "DB_PATH", str(db_path))
    from bot import estado as estado_mod
    monkeypatch.setattr(estado_mod, "DB_PATH", str(db_path), raising=False)
    estado_mod.init_estado_db()
    return estado_mod


LID = "2611507904001"


def test_sem_bloqueio_no_inicio(db_estado):
    assert db_estado.verificacao_bloqueada(LID) is None


def test_bloquear_devolve_segundos_restantes(db_estado):
    db_estado.iniciar_verificacao(LID)
    db_estado.bloquear_verificacao(LID)
    restante = db_estado.verificacao_bloqueada(LID)
    assert restante is not None
    # 15 min = 900s; tolera o tempo de execução do teste
    assert 840 < restante <= 900


def test_bloqueio_sobrevive_a_nova_tentativa_de_iniciar(db_estado):
    """O bug original: iniciar_verificacao zerava tudo e liberava o atacante."""
    db_estado.iniciar_verificacao(LID)
    db_estado.bloquear_verificacao(LID)
    db_estado.iniciar_verificacao(LID)          # atacante manda outra mensagem
    assert db_estado.verificacao_bloqueada(LID) is not None


def test_bloqueio_expira(db_estado):
    db_estado.iniciar_verificacao(LID)
    db_estado.bloquear_verificacao(LID)
    # empurra o vencimento pro passado
    conn = sqlite3.connect(str(db_estado.DB_PATH))
    conn.execute(
        "UPDATE verificacao_pendente SET bloqueado_ate = ? WHERE lid = ?",
        ((datetime.now() - timedelta(seconds=1)).isoformat(), LID),
    )
    conn.commit()
    conn.close()
    assert db_estado.verificacao_bloqueada(LID) is None


def test_bloqueio_zera_progresso(db_estado):
    """Ao sair do bloqueio o atacante recomeça do CRM, não do estágio telefone."""
    db_estado.iniciar_verificacao(LID)
    db_estado.avancar_verificacao_para_telefone(LID, "12345")
    db_estado.bloquear_verificacao(LID)
    conn = sqlite3.connect(str(db_estado.DB_PATH))
    conn.row_factory = sqlite3.Row
    row = conn.execute(
        "SELECT etapa, crm, tentativas FROM verificacao_pendente WHERE lid = ?", (LID,)
    ).fetchone()
    conn.close()
    assert row["etapa"] == "crm"
    assert row["crm"] is None
    assert row["tentativas"] == 0


def test_pendencia_bloqueada_nao_conta_como_fluxo_ativo(db_estado):
    """get_verificacao_pendente não pode devolver uma linha bloqueada como pendência
    normal — senão o webhook trataria o bloqueado como fluxo em andamento."""
    db_estado.iniciar_verificacao(LID)
    db_estado.bloquear_verificacao(LID)
    assert db_estado.get_verificacao_pendente(LID) is None


def test_lids_diferentes_nao_compartilham_bloqueio(db_estado):
    db_estado.iniciar_verificacao(LID)
    db_estado.bloquear_verificacao(LID)
    assert db_estado.verificacao_bloqueada("9999999999999") is None


def test_laco_do_atacante_para_no_bloqueio(db_estado):
    """Reproduz o ataque real: rodadas de 3 palpites, reiniciadas indefinidamente.

    Sequência que o webhook executa por mensagem recebida no caminho LID:
      get_verificacao_pendente -> se None, iniciar_verificacao
      -> a cada palpite errado, incrementar_tentativa_verificacao
      -> ao atingir MAX_TENT, encerra a rodada
    Antes do conserto, 'encerrar' era remover a linha, e a rodada seguinte
    recomeçava com tentativas=0. Agora encerra bloqueando.
    """
    MAX_TENT = 3
    e = db_estado

    # rodada 1 — atacante gasta as 3 tentativas
    assert e.get_verificacao_pendente(LID) is None
    e.iniciar_verificacao(LID)
    e.avancar_verificacao_para_telefone(LID, "12345")
    for _ in range(MAX_TENT):
        e.incrementar_tentativa_verificacao(LID)
    v = e.get_verificacao_pendente(LID)
    assert v["tentativas"] >= MAX_TENT
    e.bloquear_verificacao(LID)          # o que o webhook faz agora

    # rodada 2 — próxima mensagem do atacante NÃO pode abrir palpite novo
    assert e.verificacao_bloqueada(LID) is not None
    e.iniciar_verificacao(LID)
    assert e.verificacao_bloqueada(LID) is not None, \
        "iniciar_verificacao liberou o bloqueio — regressão do bug original"
    assert e.get_verificacao_pendente(LID) is None, \
        "LID bloqueado não pode aparecer como fluxo ativo"
