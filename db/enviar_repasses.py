"""
Envia mensagens de repasse via Evolution API para todos os médicos ativos
com telefone cadastrado e repasse não enviado na competência informada.
"""
import os
import sys
import time
import requests
from datetime import datetime
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn
from mensagem import formatar_mensagem, formatar_apresentacao

EVOLUTION_URL      = os.environ["EVOLUTION_URL"]
EVOLUTION_INSTANCE = os.environ["EVOLUTION_INSTANCE"]
EVOLUTION_APIKEY   = os.environ["EVOLUTION_APIKEY"]
DELAY_ENTRE_ENVIOS = 5   # segundos entre médicos (evita bloqueio do WhatsApp)
DELAY_APRES_RELAT  = 60  # segundos entre apresentação e relatório no mesmo médico


def enviar_mensagem(telefone: str, texto: str) -> bool:
    url = f"{EVOLUTION_URL}/message/sendText/{EVOLUTION_INSTANCE}"
    headers = {
        "apikey": EVOLUTION_APIKEY,
        "Content-Type": "application/json",
    }
    payload = {
        "number": telefone,
        "text": texto,
    }
    r = requests.post(url, headers=headers, json=payload, timeout=15)
    r.raise_for_status()
    return True


if __name__ == "__main__":
    competencia = input("Competência a enviar (YYYY-MM, ex: 2026-01): ").strip()

    conn = get_conn()

    pendentes = conn.execute("""
        SELECT m.crm, m.nome, m.telefone, m.link_powerbi, m.rateio_fixo, m.ativo, m.sexo,
               m.apresentacao_enviada,
               r.competencia, r.mes_referencia, r.vlr_produtividade, r.vlr_cirurgia,
               r.vlr_consulta, r.vlr_bruto, r.vlr_imposto, r.vlr_rateio,
               r.vlr_glosa, r.vlr_liquido, r.variacao_pct,
               r.num_procedimentos, r.mensagem_enviada, r.id as repasse_id
        FROM repasses r
        JOIN medicos m ON m.crm = r.crm
        WHERE r.competencia = ?
          AND r.mensagem_enviada = 0
          AND m.ativo = 1
          AND m.telefone != ''
        ORDER BY m.nome
    """, (competencia,)).fetchall()

    if not pendentes:
        print(f"Nenhum repasse pendente para competência {competencia}.")
        conn.close()
        sys.exit(0)

    print(f"\n{len(pendentes)} mensagem(ns) a enviar para competência {competencia}.")
    print("─" * 50)

    sem_telefone = conn.execute("""
        SELECT m.nome FROM repasses r
        JOIN medicos m ON m.crm = r.crm
        WHERE r.competencia = ? AND m.telefone = '' AND m.ativo = 1
    """, (competencia,)).fetchall()

    if sem_telefone:
        print(f"⚠️  {len(sem_telefone)} médico(s) sem telefone (serão ignorados):")
        for row in sem_telefone:
            print(f"   • {row['nome']}")
        print()

    confirma = input(f"Confirma envio para {len(pendentes)} médico(s)? (s/n): ").strip().lower()
    if confirma != "s":
        print("Envio cancelado.")
        conn.close()
        sys.exit(0)

    enviados  = 0
    erros     = []
    pulados   = 0

    for row in pendentes:
        medico  = dict(row)
        repasse = dict(row)
        nome    = medico["nome"].title()
        crm     = medico["crm"]

        if repasse["vlr_bruto"] == 0:
            print(f"  ⏭️  {nome} — pulado (sem receita no mês)")
            pulados += 1
            continue

        if repasse["vlr_liquido"] < 0:
            print(f"  ⏭️  {nome} — pulado (líquido negativo)")
            pulados += 1
            continue
        ano_comp = int(repasse["competencia"].split("-")[0])

        melhor_row = conn.execute(
            "SELECT competencia, vlr_liquido FROM repasses WHERE crm = ? ORDER BY vlr_liquido DESC LIMIT 1",
            (crm,)
        ).fetchone()
        melhor_mes = dict(melhor_row) if melhor_row else None

        ano_ref = int(repasse["mes_referencia"].split("-")[0])
        acum_row = conn.execute(
            "SELECT SUM(vlr_liquido) as total FROM repasses WHERE crm = ? AND mes_referencia LIKE ?",
            (crm, f"{ano_ref}-%")
        ).fetchone()
        acumulado_ano = acum_row["total"] if acum_row else None

        ano, mes = map(int, repasse["competencia"].split("-"))
        comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
        ant_row = conn.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
            (crm, comp_ant)
        ).fetchone()
        liquido_anterior = ant_row["vlr_liquido"] if ant_row else None

        try:
            # 1) Apresentação one-shot — só se ainda não foi enviada pra esse médico
            if not medico.get("apresentacao_enviada"):
                apres = formatar_apresentacao(medico)
                enviar_mensagem(medico["telefone"], apres)
                conn.execute(
                    "UPDATE medicos SET apresentacao_enviada = 1 WHERE crm = ?",
                    (crm,)
                )
                conn.commit()
                print(f"  📩 {nome} — apresentação enviada (aguardando {DELAY_APRES_RELAT}s...)")
                time.sleep(DELAY_APRES_RELAT)

            # 2) Relatório do mês
            texto = formatar_mensagem(medico, repasse, melhor_mes, acumulado_ano, liquido_anterior)
            enviar_mensagem(medico["telefone"], texto)

            conn.execute("""
                UPDATE repasses
                SET mensagem_enviada = 1, data_envio = ?
                WHERE id = ?
            """, (datetime.now().isoformat(), repasse["repasse_id"]))
            conn.commit()

            print(f"  ✅ {nome}")
            enviados += 1

        except Exception as e:
            print(f"  ❌ {nome} — {e}")
            erros.append(nome)

        if row != pendentes[-1]:
            time.sleep(DELAY_ENTRE_ENVIOS)

    conn.close()

    print(f"\n{'─'*50}")
    print(f"Enviados: {enviados} | Erros: {len(erros)} | Pulados: {pulados}")
    if erros:
        print("Falhas:")
        for n in erros:
            print(f"  • {n}")
