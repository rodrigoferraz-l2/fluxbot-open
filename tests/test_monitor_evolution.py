"""Testa scripts/monitor_evolution.py — lógica de decisão pura.

Sem rede, sem docker, sem Telegram real. Só o miolo: cruzamento do limiar
de desconexão, dedup de alertas, mascaramento de telefone e parse de log.
"""
import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "monitor_evolution",
    Path(__file__).resolve().parent.parent / "scripts" / "monitor_evolution.py",
)
mon = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mon)

THRESH = 600      # 10 min
RE_ALERT = 10800  # 3h


# ─── mask_phone ───────────────────────────────────────────────────────

def test_mask_phone_mascara_miolo():
    assert mon.mask_phone("5581999990000") == "5581*******00"


def test_mask_phone_dentro_de_texto():
    out = mon.mask_phone("msg de 5581988887777 ignorada")
    assert "988887" not in out
    assert out.startswith("msg de 5581")
    assert out.endswith("77 ignorada")


def test_mask_phone_sem_numero_inalterado():
    assert mon.mask_phone("Duplicated ignored") == "Duplicated ignored"


def test_mask_phone_nao_mascara_numero_curto():
    # 4 dígitos não é telefone; fica intacto
    assert mon.mask_phone("erro 2110") == "erro 2110"


# ─── decide_connection: cruzamento do limiar ──────────────────────────

def test_conn_open_sem_alerta():
    st = {"last_open": 1000, "alerted": False, "last_alert": 0}
    new, msg = mon.decide_connection(st, True, 1000, THRESH, RE_ALERT)
    assert msg is None
    assert new["last_open"] == 1000 and new["alerted"] is False


def test_conn_down_abaixo_do_limiar_nao_alerta():
    st = {"last_open": 1000, "alerted": False, "last_alert": 0}
    # 5 min fora, limiar 10 min
    new, msg = mon.decide_connection(st, False, 1000 + 300, THRESH, RE_ALERT)
    assert msg is None
    assert new["alerted"] is False
    assert new["last_open"] == 1000  # preserva a última vez que viu open


def test_conn_down_cruza_limiar_alerta_uma_vez():
    st = {"last_open": 1000, "alerted": False, "last_alert": 0}
    new, msg = mon.decide_connection(st, False, 1000 + 601, THRESH, RE_ALERT)
    assert msg is not None and "DESCONECTADA" in msg
    assert new["alerted"] is True
    assert new["last_alert"] == 1000 + 601


def test_conn_down_ja_alertado_nao_repete():
    st = {"last_open": 1000, "alerted": True, "last_alert": 1601}
    # +1 min depois do alerta, ainda dentro da janela de re-alerta
    new, msg = mon.decide_connection(st, False, 1601 + 60, THRESH, RE_ALERT)
    assert msg is None
    assert new["alerted"] is True
    assert new["last_alert"] == 1601  # inalterado


def test_conn_down_re_alerta_apos_janela():
    st = {"last_open": 1000, "alerted": True, "last_alert": 1601}
    new, msg = mon.decide_connection(st, False, 1601 + RE_ALERT, THRESH, RE_ALERT)
    assert msg is not None and "ainda desconectada" in msg
    assert new["last_alert"] == 1601 + RE_ALERT


def test_conn_recuperacao_manda_mensagem_e_limpa():
    st = {"last_open": 1000, "alerted": True, "last_alert": 1601}
    new, msg = mon.decide_connection(st, True, 5000, THRESH, RE_ALERT)
    assert msg is not None and "reconectada" in msg
    assert new["alerted"] is False
    assert new["last_open"] == 5000
    assert new["last_alert"] == 0


def test_conn_recuperacao_sem_ter_alertado_e_silenciosa():
    # caiu por 5 min (abaixo do limiar) e voltou — nunca alertou, não avisa recovery
    st = {"last_open": 1000, "alerted": False, "last_alert": 0}
    new, msg = mon.decide_connection(st, True, 1300, THRESH, RE_ALERT)
    assert msg is None
    assert new["alerted"] is False


# ─── decide_restart: auto-heal com cooldown ───────────────────────────

COOLDOWN = 1800  # 30 min


def test_restart_nao_dispara_com_instancia_open():
    st = {"last_open": 1000, "last_restart": 0}
    assert mon.decide_restart(st, True, 1000 + 9999, THRESH, COOLDOWN) is False


def test_restart_nao_dispara_abaixo_do_limiar():
    # blip de 5 min não reinicia nada
    st = {"last_open": 1000, "last_restart": 0}
    assert mon.decide_restart(st, False, 1000 + 300, THRESH, COOLDOWN) is False


def test_restart_dispara_ao_cruzar_limiar():
    st = {"last_open": 1000, "last_restart": 0}
    assert mon.decide_restart(st, False, 1000 + 601, THRESH, COOLDOWN) is True


def test_restart_respeita_cooldown():
    # restart há 10 min não resolveu — segura até completar o cooldown
    st = {"last_open": 1000, "last_restart": 2000}
    assert mon.decide_restart(st, False, 2000 + 600, THRESH, COOLDOWN) is False


def test_restart_tenta_de_novo_apos_cooldown():
    st = {"last_open": 1000, "last_restart": 2000}
    assert mon.decide_restart(st, False, 2000 + COOLDOWN, THRESH, COOLDOWN) is True


def test_restart_state_antigo_sem_last_restart():
    # state file gravado por versão anterior do monitor não tem a chave
    st = {"last_open": 1000, "alerted": True, "last_alert": 1601}
    assert mon.decide_restart(st, False, 1000 + 601, THRESH, COOLDOWN) is True


# ─── parse / build de "Duplicated ignored" ────────────────────────────

def test_parse_duplicated_encontra_linhas():
    log = (
        "[INFO] webhook received\n"
        "[WARN] Duplicated ignored 5581999990000@s.whatsapp.net\n"
        "[INFO] outra coisa\n"
        "[WARN] Duplicated ignored 5581988887777@s.whatsapp.net\n"
    )
    lines = mon.parse_duplicated_lines(log)
    assert len(lines) == 2


def test_parse_duplicated_vazio():
    assert mon.parse_duplicated_lines("[INFO] tudo normal\n") == []


def test_build_duplicated_alert_none_sem_linhas():
    assert mon.build_duplicated_alert([]) is None


def test_build_duplicated_alert_conta_e_mascara():
    lines = [
        "[WARN] Duplicated ignored 5581999990000@s.whatsapp.net",
        "[WARN] Duplicated ignored 5581988887777@s.whatsapp.net",
    ]
    msg = mon.build_duplicated_alert(lines)
    assert "2 msg" in msg
    # número real não pode aparecer no alerta
    assert "988887777" not in msg
    assert "5581" in msg  # prefixo preservado


# ─── _fmt_dur ─────────────────────────────────────────────────────────

def test_fmt_dur():
    assert mon._fmt_dur(45) == "45s"
    assert mon._fmt_dur(600) == "10min"
    assert mon._fmt_dur(3660) == "1h01min"
