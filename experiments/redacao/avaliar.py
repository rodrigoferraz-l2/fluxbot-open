"""Executar apenas na PoC isolada, com fatos agregados previamente conferidos."""
import asyncio,json,os
from pathlib import Path
from prototipo import Fatos,criar_agente,redigir

async def main():
    agent=criar_agente(os.environ['ANTHROPIC_API_KEY'],os.environ.get('CLAUDE_MODEL','claude-haiku-4-5-20251001'))
    for i,row in enumerate(json.loads(Path('fatos.json').read_text())):
        objetivo=row.pop('objetivo')
        f=Fatos(**row)
        result=await redigir(agent,f,objetivo)
        print(json.dumps({'caso':i+1,'modo':f.modo,'antes':f.anterior,**result},ensure_ascii=False),flush=True)

if __name__=='__main__':asyncio.run(main())
