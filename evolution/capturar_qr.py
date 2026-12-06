#!/usr/bin/env python3
"""
Captura o QR Code da Evolution API via WebSocket e abre como imagem.
"""
import asyncio
import base64
import json
import subprocess
import sys
import os

try:
    import websockets
except ImportError:
    print("Instalando websockets...")
    subprocess.check_call([sys.executable, "-m", "pip", "install", "websockets", "-q"])
    import websockets

_instance = os.environ.get("EVOLUTION_INSTANCE", "medicos-repasse")
API_URL = os.environ.get("EVOLUTION_URL", "http://localhost:8080").replace("http", "ws") + f"/{_instance}/websocket"
API_KEY = os.environ.get("EVOLUTION_APIKEY", "")
if not API_KEY:
    print("Erro: variável EVOLUTION_APIKEY não definida.")
    sys.exit(1)

async def capturar_qr():
    print(f"Conectando ao WebSocket: {API_URL}")
    try:
        async with websockets.connect(
            API_URL,
            additional_headers={"apikey": API_KEY}
        ) as ws:
            print("Conectado! Aguardando QR Code...")
            async for message in ws:
                try:
                    data = json.loads(message)
                    event = data.get("event", "")
                    print(f"Evento recebido: {event}")

                    if event in ("qrcode.updated", "qr"):
                        qr_data = data.get("data", {})
                        b64 = qr_data.get("qrcode", {}).get("base64", "") or qr_data.get("base64", "")

                        if b64:
                            b64 = b64.replace("data:image/png;base64,", "")
                            path = "/tmp/qrcode_ws.png"
                            with open(path, "wb") as f:
                                f.write(base64.b64decode(b64))
                            print(f"\nQR Code salvo em {path}")
                            subprocess.run(["open", path])
                            return
                        else:
                            print("Evento QR sem base64:", json.dumps(qr_data)[:200])

                    elif event == "connection.update":
                        state = data.get("data", {}).get("state", "")
                        print(f"  Estado da conexao: {state}")
                        if state == "open":
                            print("WhatsApp conectado com sucesso!")
                            return

                except json.JSONDecodeError:
                    print("Mensagem nao-JSON:", message[:100])

    except Exception as e:
        print(f"Erro WebSocket: {e}")

if __name__ == "__main__":
    asyncio.run(capturar_qr())
