# app/notifications.py

from typing import Any, Dict
from fastapi import WebSocket

clients = []

async def notify_clients(message: Dict[str, Any]):
    for client in clients:
        await client.send_json(message)

async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    clients.append(websocket)
    try:
        while True:
            data = await websocket.receive_text()
    except Exception as e:
        print(f"WebSocket connection closed with exception: {e}")
    finally:
        clients.remove(websocket)
