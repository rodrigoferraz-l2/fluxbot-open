"""
Cria médicos de teste com 24 meses de histórico realista.
Gera repasses + procedimentos individuais (cirurgias e consultas) por competência.

Uso:
    python3 db/seed_teste.py
    python3 db/seed_teste.py --remover   # remove os registros de teste
"""
import os
import sys
import random
import argparse
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn, init_db
from constants import FATOR_SPLIT_MR, ALIQUOTA_IMPOSTO

MEDICOS_TESTE = [
    {"crm": "T001", "nome": "ANA EXEMPLO",  "telefone": "5581999990002"},
    {"crm": "999001", "nome": "BRUNO TESTE", "telefone": "5581999990001"},
    {"crm": "T003", "nome": "CARLA DEMO",     "telefone": "5581999990003"},
]

# Perfis: (prod_base, cir_base, cons_base, rateio_base, glosa_chance, pct_cir_proc)
# pct_cir_proc = fração dos procedimentos que são cirurgias
PERFIS = {
    "T001": dict(prod=1800, cir=900,  cons=4200, rateio=0, glosa_chance=0.15, pct_cir=0.18),
    "999001": dict(prod=2200, cir=1800, cons=2800, rateio=0, glosa_chance=0.20, pct_cir=0.35),
    "T003": dict(prod=1200, cir=400,  cons=5500, rateio=0, glosa_chance=0.10, pct_cir=0.07),
}

# 24 meses: 2024-03 a 2026-02
COMPETENCIAS = [
    (ano, mes)
    for ano in range(2024, 2027)
    for mes in range(1, 13)
    if (ano, mes) >= (2024, 3) and (ano, mes) <= (2026, 2)
]

SAZONALIDADE = {
    1: 0.85, 2: 0.80, 3: 0.90, 4: 0.95,
    5: 1.00, 6: 1.05, 7: 1.10, 8: 1.05,
    9: 1.00, 10: 1.10, 11: 1.15, 12: 0.75,
}

# ---------------------------------------------------------------------------
# Dados realistas para geração de procedimentos
# ---------------------------------------------------------------------------

NOMES_MASCULINOS = [
    "ANTONIO CARLOS SILVA", "JOSE ROBERTO SANTOS", "FRANCISCO ALVES LIMA",
    "PEDRO HENRIQUE COSTA", "JOAO PAULO FERREIRA", "LUIS FERNANDO SOUZA",
    "CARLOS EDUARDO OLIVEIRA", "PAULO SERGIO NASCIMENTO", "MARCOS ANTONIO ROCHA",
    "RAFAEL MOREIRA GOMES", "GABRIEL RIBEIRO PEREIRA", "DIEGO TEIXEIRA ARAUJO",
    "THIAGO BARBOSA CARVALHO", "BRUNO CASTRO MENDES", "ANDERSON LIMA FREITAS",
    "LEANDRO CUNHA PINTO", "FABIO CARDOSO MOURA", "RENATO DIAS NUNES",
    "ALEX BATISTA CAMPOS", "VINICIUS RAMOS VIEIRA", "SERGIO LOPES CAVALCANTE",
    "HENRIQUE PIRES MONTEIRO", "MARCELO AZEVEDO SAMPAIO", "DANIEL MELO CORREIA",
    "GUSTAVO FONSECA BRITO", "RODRIGO MEDEIROS QUEIROZ", "FELIPE BARROS LACERDA",
    "LEONARDO ANDRADE XAVIER", "MATEUS GUIMARAES BORGES", "IGOR MACHADO TAVARES",
]

NOMES_FEMININOS = [
    "MARIA JOSE SILVA", "ANA CAROLINA SANTOS", "LUCIANA FERREIRA LIMA",
    "PATRICIA COSTA SOUZA", "FERNANDA OLIVEIRA ROCHA", "JULIANA ALVES GOMES",
    "CAMILA NASCIMENTO ARAUJO", "AMANDA RIBEIRO CARVALHO", "LARISSA MOREIRA PINTO",
    "JESSICA TEIXEIRA MENDES", "ISABELA CASTRO FREITAS", "MARIANA LIMA NUNES",
    "CAROLINA BARBOSA CAMPOS", "PRISCILA CUNHA VIEIRA", "VANESSA DIAS MONTEIRO",
    "LETICIA CARDOSO SAMPAIO", "TAIS BATISTA CORREIA", "CRISTINA RAMOS BRITO",
    "BRUNA PIRES QUEIROZ", "SABRINA AZEVEDO LACERDA", "RENATA MELO XAVIER",
    "CLAUDIA FONSECA BORGES", "MIRIAM MEDEIROS TAVARES", "ELAINE BARROS CAVALCANTE",
    "ROSANGELA ANDRADE LOPES", "SIMONE GUIMARAES MACHADO", "DEBORA PEREIRA FARIAS",
    "FLAVIA MATTOS RODRIGUES", "ADRIANA NOGUEIRA SALES", "TATIANA VIEIRA PAIVA",
]

CONVENIOS = [
    "UNIMED", "BRADESCO SAUDE", "SULAMERICA", "AMIL",
    "HAPVIDA", "NOTREDAME INTERMEDICA", "CASSI", "PARTICULAR",
    "GOLDEN CROSS", "POSTAL SAUDE", "SAUDE CAIXA", "LIFE EMPRESARIAL",
    "UNIMED NORDESTE", "MEDIAL SAUDE", "GREENLINE",
]

# (nome, cod_proc, vlr_base)
CIRURGIAS = [
    ("ARTROSCOPIA DE JOELHO - DIAGNOSTICA",         "10.101.03-4", 1200),
    ("ARTROSCOPIA DE JOELHO - MENISCECTOMIA",        "10.101.03-5", 2100),
    ("ARTROSCOPIA DE OMBRO - DIAGNOSTICA",           "10.101.04-2", 1300),
    ("COLECISTECTOMIA VIDEOLAPAROSCOPICA",           "10.201.03-3", 1800),
    ("COLECISTECTOMIA ABERTA",                       "10.201.03-1", 1400),
    ("HERNIOPLASTIA INGUINAL UNILATERAL",            "10.301.04-1", 1500),
    ("HERNIOPLASTIA INGUINAL BILATERAL",             "10.301.04-2", 2000),
    ("HERNIOPLASTIA UMBILICAL",                      "10.301.05-0", 1100),
    ("APENDICECTOMIA",                               "10.201.02-1", 1600),
    ("HEMORROIDECTOMIA",                             "10.401.01-3",  900),
    ("TIREOIDECTOMIA TOTAL",                         "10.601.03-2", 2400),
    ("TIREOIDECTOMIA PARCIAL",                       "10.601.03-1", 1900),
    ("COLECTOMIA SEGMENTAR LAPAROSCOPICA",           "10.201.06-4", 2800),
    ("HISTERECTOMIA ABDOMINAL TOTAL",                "10.801.02-1", 2200),
    ("HISTERECTOMIA LAPAROSCOPICA",                  "10.801.02-3", 2600),
    ("MASTECTOMIA SIMPLES",                          "10.701.01-1", 1900),
    ("MASTECTOMIA RADICAL MODIFICADA",               "10.701.01-3", 2500),
    ("VIDEOLAPAROSCOPIA DIAGNOSTICA",                "10.201.01-3",  800),
    ("CESARIANA",                                    "10.801.04-8", 1700),
    ("PARTO NORMAL",                                 "10.801.04-5",  950),
    ("PROSTATECTOMIA RADICAL LAPAROSCOPICA",         "10.901.02-6", 3200),
    ("NEFRECTOMIA PARCIAL LAPAROSCOPICA",            "10.901.03-4", 2600),
    ("LAPAROTOMIA EXPLORADORA",                      "10.201.01-1", 1200),
    ("FUNDOPLICATURA LAPAROSCOPICA (NISSEN)",        "10.201.05-6", 2100),
    ("COLORRETO - RESSECCAO ANTERIOR DO RETO",       "10.401.03-8", 3500),
    ("OSTEOSSINTESE DE FEMUR",                       "10.101.08-5", 2800),
    ("OSTEOSSINTESE DE TORNOZE LO",                  "10.101.11-5", 1800),
    ("ARTROPLASTIA TOTAL DE QUADRIL",                "10.101.06-9", 4500),
    ("ARTROPLASTIA TOTAL DE JOELHO",                 "10.101.05-0", 4200),
    ("SEPTOPLASTIA",                                 "10.501.03-1",  900),
    ("TURBINECTOMIA",                                "10.501.03-2",  700),
    ("AMIGDALECTOMIA",                               "10.501.01-5",  800),
]

CONSULTAS = [
    ("CONSULTA MEDICA EM ATENCAO ESPECIALIZADA",    "03.01.001.010-5", 180),
    ("CONSULTA MEDICA AMBULATORIAL",                 "03.01.001.007-5", 130),
    ("RETORNO MEDICO AMBULATORIAL",                  "03.01.001.007-6", 100),
    ("CONSULTA POS-OPERATORIA",                      "03.01.001.007-7", 140),
    ("CONSULTA DE URGENCIA/EMERGENCIA",              "03.01.001.013-0", 220),
    ("AVALIACAO PRE-ANESTESICA",                     "03.01.001.014-8", 160),
    ("CONSULTA PARA PRIMEIRO DIAGNOSTICO",           "03.01.001.015-6", 190),
    ("TELECONSULTA MEDICA",                          "03.01.001.019-9",  90),
    ("CONSULTA P/ PLANEJAMENTO TERAPEUTICO",         "03.01.001.016-4", 170),
    ("CONSULTA DE ENFERMAGEM",                       "03.01.001.018-0",  80),
    ("CONSULTA PARA RESULTADO DE EXAME",             "03.01.001.012-1", 120),
    ("VISITA HOSPITALAR",                            "03.01.001.020-2", 200),
    ("CONSULTA PARA PRESCRICAO",                     "03.01.001.021-0", 110),
    ("CONSULTA GERIATRICA",                          "03.01.001.022-9", 200),
    ("CONSULTA DE REABILITACAO",                     "03.01.001.023-7", 150),
]


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _gerar_valor(base: float, mes: int, variacao: float = 0.25) -> float:
    saz = SAZONALIDADE[mes]
    ruido = random.uniform(1 - variacao, 1 + variacao)
    return round(max(0.0, base * saz * ruido), 2)


def _calcular(prod: float, cir: float, cons: float,
               rateio: float, glosa: float) -> dict:
    bruto   = round((prod / FATOR_SPLIT_MR) + cir + cons, 2)
    imposto = round(bruto * ALIQUOTA_IMPOSTO, 2)
    liquido = round(bruto - imposto - rateio - glosa, 2)
    return {
        "vlr_bruto":   bruto,
        "vlr_imposto": imposto,
        "vlr_rateio":  rateio,
        "vlr_glosa":   glosa,
        "vlr_liquido": liquido,
    }


def _variacao(conn, crm: str, competencia: str, liquido: float):
    ano, mes = map(int, competencia.split("-"))
    ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
    row = conn.execute(
        "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
        (crm, ant),
    ).fetchone()
    if row and row["vlr_liquido"] != 0:
        return round((liquido - row["vlr_liquido"]) / abs(row["vlr_liquido"]) * 100, 1)
    return None


def _distribuir_em_n(total: float, n: int, valores_base: list) -> list:
    """Distribui `total` em `n` parcelas com variação aleatória em torno dos valores_base."""
    if n <= 0 or total <= 0:
        return []
    raw = [random.choice(valores_base) * random.uniform(0.7, 1.4) for _ in range(n)]
    total_raw = sum(raw)
    scaled = [round(v / total_raw * total, 2) for v in raw]
    diff = round(total - sum(scaled), 2)
    scaled[0] = round(scaled[0] + diff, 2)
    return scaled


def _data_aleatoria(ano: int, mes: int) -> str:
    """Retorna data aleatória dentro do mês, excluindo fins de semana."""
    import calendar
    ultimo_dia = calendar.monthrange(ano, mes)[1]
    tentativas = 0
    while tentativas < 30:
        dia = random.randint(1, ultimo_dia)
        d = date(ano, mes, dia)
        if d.weekday() < 5:  # seg–sex
            return d.isoformat()
        tentativas += 1
    return date(ano, mes, min(15, ultimo_dia)).isoformat()


def _gerar_procedimentos(conn, crm: str, competencia: str,
                          vlr_cirurgia: float, vlr_consulta: float,
                          num_proc: int, pct_cir: float):
    """Insere registros individuais na tabela procedimentos."""
    ano, mes = map(int, competencia.split("-"))

    n_cir  = max(0, round(num_proc * pct_cir))
    n_cons = max(0, num_proc - n_cir)

    # Garantir pelo menos 1 de cada se os valores existirem
    if vlr_cirurgia > 0 and n_cir == 0:
        n_cir, n_cons = 1, max(0, n_cons - 1)
    if vlr_consulta > 0 and n_cons == 0:
        n_cons, n_cir = 1, max(0, n_cir - 1)

    valores_cir  = _distribuir_em_n(vlr_cirurgia, n_cir,  [c[2] for c in CIRURGIAS])
    valores_cons = _distribuir_em_n(vlr_consulta, n_cons, [c[2] for c in CONSULTAS])

    pacientes_usados = set()

    def _paciente():
        todos = NOMES_MASCULINOS + NOMES_FEMININOS
        disponiveis = [p for p in todos if p not in pacientes_usados]
        if not disponiveis:
            disponiveis = todos
        p = random.choice(disponiveis)
        pacientes_usados.add(p)
        return p

    seq_atend = random.randint(10000000, 89999999)

    for i, vlr in enumerate(valores_cir):
        proc = random.choice(CIRURGIAS)
        paciente = _paciente()
        conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?, ?, 'cirurgia', ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """, (
            crm, competencia,
            _data_aleatoria(ano, mes),
            f"{random.randint(100000, 999999)}",
            paciente,
            f"{seq_atend + i:08d}",
            random.choice(CONVENIOS),
            proc[1], proc[0],
            round(max(50.0, vlr), 2),
        ))

    for i, vlr in enumerate(valores_cons):
        proc = random.choice(CONSULTAS)
        paciente = _paciente()
        conn.execute("""
            INSERT INTO procedimentos
                (crm, competencia, tipo, data_realizacao, cod_paciente, paciente,
                 atendimento, convenio, cod_proc, procedimento, qtd, vlr_repasse)
            VALUES (?, ?, 'consulta', ?, ?, ?, ?, ?, ?, ?, 1, ?)
        """, (
            crm, competencia,
            _data_aleatoria(ano, mes),
            f"{random.randint(100000, 999999)}",
            paciente,
            f"{seq_atend + n_cir + i:08d}",
            random.choice(CONVENIOS),
            proc[1], proc[0],
            round(max(30.0, vlr), 2),
        ))


# ---------------------------------------------------------------------------
# Inserir / Remover
# ---------------------------------------------------------------------------

def inserir(conn):
    random.seed(42)

    for m in MEDICOS_TESTE:
        conn.execute(
            "INSERT OR REPLACE INTO medicos (crm, nome, telefone, ativo) VALUES (?, ?, ?, 1)",
            (m["crm"], m["nome"], m["telefone"]),
        )
        print(f"  ✓ {m['nome']} ({m['crm']}) — {m['telefone']}")

    print(f"\nGerando {len(COMPETENCIAS)} competências para cada médico...")

    total_procs = 0

    for m in MEDICOS_TESTE:
        crm   = m["crm"]
        perf  = PERFIS[crm]
        nome  = m["nome"]
        print(f"\n  {nome}:")

        for ano, mes in COMPETENCIAS:
            competencia    = f"{ano}-{mes:02d}"
            mes_referencia = competencia

            prod  = _gerar_valor(perf["prod"], mes)
            cir   = _gerar_valor(perf["cir"],  mes)
            cons  = _gerar_valor(perf["cons"], mes)
            glosa = round(_gerar_valor(800, mes, 0.5), 2) if random.random() < perf["glosa_chance"] else 0.0
            num_proc = int(random.uniform(8, 30))

            calc = _calcular(prod, cir, cons, perf["rateio"], glosa)
            var  = _variacao(conn, crm, competencia, calc["vlr_liquido"])

            conn.execute("""
                INSERT INTO repasses
                    (crm, competencia, mes_referencia, vlr_produtividade, vlr_cirurgia,
                     vlr_consulta, vlr_bruto, vlr_imposto, vlr_rateio, vlr_glosa,
                     vlr_liquido, num_procedimentos, variacao_pct)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(crm, competencia) DO UPDATE SET
                    mes_referencia    = excluded.mes_referencia,
                    vlr_produtividade = excluded.vlr_produtividade,
                    vlr_cirurgia      = excluded.vlr_cirurgia,
                    vlr_consulta      = excluded.vlr_consulta,
                    vlr_bruto         = excluded.vlr_bruto,
                    vlr_imposto       = excluded.vlr_imposto,
                    vlr_rateio        = excluded.vlr_rateio,
                    vlr_glosa         = excluded.vlr_glosa,
                    vlr_liquido       = excluded.vlr_liquido,
                    num_procedimentos = excluded.num_procedimentos,
                    variacao_pct      = excluded.variacao_pct
            """, (crm, competencia, mes_referencia, prod, cir, cons,
                  calc["vlr_bruto"], calc["vlr_imposto"], calc["vlr_rateio"],
                  calc["vlr_glosa"], calc["vlr_liquido"], num_proc, var))

            # Limpa procedimentos antigos desta competência antes de reinserir
            conn.execute(
                "DELETE FROM procedimentos WHERE crm = ? AND competencia = ?",
                (crm, competencia)
            )
            _gerar_procedimentos(conn, crm, competencia, cir, cons, num_proc, perf["pct_cir"])
            total_procs += num_proc

            glosa_str = f" | glosa R${glosa:,.0f}" if glosa else ""
            print(f"    {competencia}  liq R${calc['vlr_liquido']:>8,.2f}  {num_proc:2d} procs{glosa_str}")

    conn.commit()
    print(f"\n✅ {len(MEDICOS_TESTE) * len(COMPETENCIAS)} repasses + {total_procs} procedimentos criados.")


def remover(conn):
    crms = [m["crm"] for m in MEDICOS_TESTE]
    placeholders = ",".join("?" * len(crms))
    conn.execute(f"DELETE FROM procedimentos WHERE crm IN ({placeholders})", crms)
    conn.execute(f"DELETE FROM repasses      WHERE crm IN ({placeholders})", crms)
    conn.execute(f"DELETE FROM medicos       WHERE crm IN ({placeholders})", crms)
    conn.commit()
    print(f"Médicos de teste removidos: {[m['nome'] for m in MEDICOS_TESTE]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--remover", action="store_true", help="Remove os médicos de teste")
    args = parser.parse_args()

    init_db()
    conn = get_conn()

    if args.remover:
        remover(conn)
    else:
        print("Cadastrando médicos de teste...")
        inserir(conn)

    conn.close()
