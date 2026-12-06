"""
Baixa os master Excel do SharePoint e importa no medicos.db.

Uso:
    python3 db/atualizar_db_sharepoint.py
    python3 db/atualizar_db_sharepoint.py --dry-run   # só baixa, não importa
"""
import os
import sys
import argparse
import tempfile
import shutil
import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(__file__), "..", ".env"))

sys.path.insert(0, os.path.dirname(__file__))

TENANT_ID     = os.environ.get("AZURE_TENANT_ID")
CLIENT_ID     = os.environ.get("AZURE_CLIENT_ID")
CLIENT_SECRET = os.environ.get("AZURE_CLIENT_SECRET")

SHAREPOINT_HOST = "example.sharepoint.com"
SITE_PATH       = "/sites/ExampleClinic"

MASTER_FILES = {
    "db geral produtividade.xlsx": "db geral produtividade.xlsx",
    "db geral cirurgia.xlsx":      "db geral cirurgia.xlsx",
    "db geral consulta.xlsx":      "db geral consulta.xlsx",
    "db_glosa.xlsx":               "GLOSA/db_glosa.xlsx",
    "Rateio0125xlsx.xlsx":         "RateioMensal/Rateio0125xlsx.xlsx",
}


def get_token() -> str:
    resp = requests.post(
        f"https://login.microsoftonline.com/{TENANT_ID}/oauth2/v2.0/token",
        data={
            "grant_type":    "client_credentials",
            "client_id":     CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "scope":         "https://graph.microsoft.com/.default",
        },
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def get_site_id(token: str) -> str:
    resp = requests.get(
        f"https://graph.microsoft.com/v1.0/sites/{SHAREPOINT_HOST}:{SITE_PATH}",
        headers={"Authorization": f"Bearer {token}"},
    )
    resp.raise_for_status()
    return resp.json()["id"]


def baixar_arquivo(token: str, site_id: str, sharepoint_path: str, destino: str):
    resp = requests.get(
        f"https://graph.microsoft.com/v1.0/sites/{site_id}/drive/root:/{sharepoint_path}:/content",
        headers={"Authorization": f"Bearer {token}"},
        stream=True,
    )
    resp.raise_for_status()
    with open(destino, "wb") as f:
        for chunk in resp.iter_content(chunk_size=8192):
            f.write(chunk)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true", help="Só baixa os arquivos, não importa")
    parser.add_argument("--offset",  type=int, default=3, help="Offset de meses entre competencia e mes_referencia (Clínica Exemplo: +3)")
    parser.add_argument(
        "--no-supabase-sync", action="store_true",
        help="Pula o sync com FluxBoard Supabase (útil pra debugar SQLite isolado)",
    )
    args = parser.parse_args()

    if not all([TENANT_ID, CLIENT_ID, CLIENT_SECRET]):
        print("Erro: AZURE_TENANT_ID, AZURE_CLIENT_ID ou AZURE_CLIENT_SECRET não definidos no ambiente.")
        sys.exit(1)

    print("Autenticando no SharePoint...")
    token   = get_token()
    site_id = get_site_id(token)
    print(f"  Site ID: {site_id[:40]}...")

    pasta_tmp = tempfile.mkdtemp(prefix="tope_import_")
    print(f"\nBaixando arquivos para: {pasta_tmp}")

    for nome_local, caminho_sp in MASTER_FILES.items():
        destino = os.path.join(pasta_tmp, nome_local)
        print(f"  ↓ {caminho_sp}...", end=" ", flush=True)
        try:
            baixar_arquivo(token, site_id, caminho_sp, destino)
            size_kb = os.path.getsize(destino) / 1024
            print(f"✓ ({size_kb:.0f} KB)")
        except Exception as e:
            print(f"✗ ERRO: {e}")
            sys.exit(1)

    # db_glosa.xlsx já está com o nome correto após o download — nenhum rename necessário

    if args.dry_run:
        print(f"\n✅ Arquivos baixados em: {pasta_tmp}")
        print("   (--dry-run: import não executado)")
        return

    print("\nImportando para medicos.db...")
    from schema import init_db, get_conn
    from importar_tudo import detectar_competencias, importar_competencia, avancar_mes

    init_db()
    conn = get_conn()

    competencias = detectar_competencias(pasta_tmp)
    if not competencias:
        print("Nenhuma competência encontrada nos arquivos.")
        sys.exit(1)

    print(f"\n  {len(competencias)} competência(s) encontrada(s):")
    for ano, mes in competencias:
        ref_ano, ref_mes = avancar_mes(ano, mes, args.offset)
        print(f"    {ano}-{mes:02d}  →  mes_referencia: {ref_ano}-{ref_mes:02d}")

    from import_repasses import normalizar
    medicos_db    = conn.execute("SELECT crm, nome FROM medicos").fetchall()
    nome_para_crm = {normalizar(m["nome"]): m["crm"] for m in medicos_db}

    total_inseridos       = 0
    todos_sem_cadastro    = set()

    for comp_ano, comp_mes in competencias:
        ref_ano, ref_mes = avancar_mes(comp_ano, comp_mes, args.offset)
        competencia = f"{comp_ano}-{comp_mes:02d}"
        print(f"\n── {competencia} ──────────────────────────")
        inseridos, sem_cad = importar_competencia(
            conn, pasta_tmp, comp_ano, comp_mes, ref_ano, ref_mes, nome_para_crm
        )
        print(f"   ✅ {inseridos} repasse(s) salvos")
        total_inseridos += inseridos
        todos_sem_cadastro.update(sem_cad)

    print("\nRecalculando variação percentual...")
    todos = conn.execute(
        "SELECT crm, competencia, vlr_liquido FROM repasses ORDER BY crm, competencia"
    ).fetchall()
    for row in todos:
        ano, mes = map(int, row["competencia"].split("-"))
        comp_ant = f"{ano}-{mes-1:02d}" if mes > 1 else f"{ano-1}-12"
        ant = conn.execute(
            "SELECT vlr_liquido FROM repasses WHERE crm = ? AND competencia = ?",
            (row["crm"], comp_ant)
        ).fetchone()
        if ant and ant["vlr_liquido"] != 0:
            var = round((row["vlr_liquido"] - ant["vlr_liquido"]) / abs(ant["vlr_liquido"]) * 100, 1)
        else:
            var = None
        conn.execute(
            "UPDATE repasses SET variacao_pct = ? WHERE crm = ? AND competencia = ?",
            (var, row["crm"], row["competencia"])
        )
    conn.commit()

    print("\nImportando atendimentos linha a linha...")
    from importar_procedimentos import importar_cirurgias, importar_consultas, importar_produtividade, importar_glosas
    total_proc = 0
    for comp_ano, comp_mes in competencias:
        competencia = f"{comp_ano}-{comp_mes:02d}"
        # Preserva CRMs de teste (T*) — dados fictícios para QA
        conn.execute("DELETE FROM procedimentos WHERE competencia = ? AND crm NOT LIKE 'T%'", (competencia,))
        cir  = importar_cirurgias(conn, pasta_tmp, nome_para_crm, competencia)
        cons = importar_consultas(conn, pasta_tmp, nome_para_crm, competencia)
        prod = importar_produtividade(conn, pasta_tmp, nome_para_crm, competencia)
        total_proc += cir + cons + prod
        print(f"   {competencia}: {cir} cir + {cons} cons + {prod} prod")

    print("\nImportando glosas detalhadas...")
    gls = importar_glosas(conn, pasta_tmp, nome_para_crm)
    print(f"   {gls} glosa(s) importada(s)")
    conn.commit()
    conn.close()

    print(f"\n{'═'*50}")
    print(f"Total importado: {total_inseridos} repasse(s)")

    if todos_sem_cadastro:
        print(f"\n⚠️  {len(todos_sem_cadastro)} médico(s) nos Excel sem cadastro:")
        for nome in sorted(todos_sem_cadastro):
            print(f"   • {nome}")

    # ─── Hook FluxBoard Supabase sync ─────────────────────────────────
    if args.no_supabase_sync:
        print("\n⏭  Sync FluxBoard pulado (--no-supabase-sync)")
    else:
        clinic_id = os.environ.get("CLINIC_ID")
        if not clinic_id:
            print("\n⚠️  CLINIC_ID não setado — sync FluxBoard ignorado")
        else:
            print("\n🔄 Sincronizando com FluxBoard Supabase...")
            try:
                from supabase_sync import run_sync
                from schema import DB_PATH
                resumo = run_sync(
                    target_clinic_id=clinic_id,
                    sqlite_path=DB_PATH,
                )
                print(f"   Sync OK: {resumo['sucessos']} repasses, "
                      f"{len(resumo['erros'])} erros, "
                      f"{resumo['duracao_s']:.0f}s")
            except Exception as e:
                # Best-effort: nunca falha o atualizar_db
                print(f"   ⚠️  Sync falhou (não-fatal): {e}")
                try:
                    from supabase_sync import alertar_gestor
                    alertar_gestor(
                        "🔴 FluxBoard sync NÃO INICIOU",
                        f"atualizar_db_sharepoint concluiu OK,\n"
                        f"mas sync não rodou: {e}",
                    )
                except Exception:
                    pass

    print(f"\n✅ medicos.db atualizado com sucesso.")
    try:
        shutil.rmtree(pasta_tmp)
        print(f"   Arquivos temporários removidos.")
    except Exception as e:
        print(f"   (aviso: não foi possível remover {pasta_tmp}: {e})")


if __name__ == "__main__":
    main()
