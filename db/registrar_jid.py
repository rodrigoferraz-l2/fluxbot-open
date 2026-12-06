"""
Registra o whatsapp_jid de um médico (para suporte a contas LID).

Uso:
    python3 db/registrar_jid.py
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from schema import get_conn

if __name__ == "__main__":
    conn = get_conn()

    medicos = conn.execute("SELECT crm, nome, telefone, whatsapp_jid FROM medicos WHERE ativo = 1 ORDER BY nome").fetchall()
    print(f"{'#':<4} {'NOME':<40} {'TELEFONE':<16} {'JID ATUAL'}")
    print("-" * 85)
    for i, m in enumerate(medicos):
        print(f"{i:<4} {m['nome'][:39]:<40} {m['telefone'] or '':<16} {m['whatsapp_jid'] or ''}")

    idx = input("\nNúmero do médico: ").strip()
    med = medicos[int(idx)]

    print(f"\nMédico: {med['nome']}")
    print(f"JID atual: {med['whatsapp_jid'] or '(nenhum)'}")
    jid = input("Novo whatsapp_jid (ex: 178713723437213@lid ou deixe em branco para limpar): ").strip()

    conn.execute("UPDATE medicos SET whatsapp_jid = ? WHERE crm = ?", (jid or None, med["crm"]))
    conn.commit()
    conn.close()
    print(f"✅ JID atualizado para: {jid or '(removido)'}")
