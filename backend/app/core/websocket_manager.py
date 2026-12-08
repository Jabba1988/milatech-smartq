"""
Менеджер WebSocket-подключений для табло и рабочих мест.
"""
import json
from typing import Dict, List, Set
from fastapi import WebSocket
from datetime import datetime, timezone


class ConnectionManager:
    def __init__(self):
        # channel -> список подключений
        self.active_connections: Dict[str, List[WebSocket]] = {}
        # Подключения по типу: "board", "doctor", "registrar"
        self.connections_by_type: Dict[str, Set[WebSocket]] = {
            "board": set(),
            "doctor": set(),
            "registrar": set(),
        }

    async def connect(self, websocket: WebSocket, channel: str, connection_type: str = "board"):
        """Подключает клиента к каналу."""
        await websocket.accept()
        
        if channel not in self.active_connections:
            self.active_connections[channel] = []
        self.active_connections[channel].append(websocket)
        
        if connection_type in self.connections_by_type:
            self.connections_by_type[connection_type].add(websocket)

    def disconnect(self, websocket: WebSocket, channel: str, connection_type: str = "board"):
        """Отключает клиента."""
        if channel in self.active_connections:
            self.active_connections[channel] = [
                c for c in self.active_connections[channel] if c != websocket
            ]
        
        if connection_type in self.connections_by_type:
            self.connections_by_type[connection_type].discard(websocket)

    async def broadcast(self, channel: str, message: dict):
        """Рассылает сообщение всем подключённым в канале."""
        if channel not in self.active_connections:
            return
        
        disconnected = []
        for connection in self.active_connections[channel]:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        
        # Удаляем отключённые соединения
        for conn in disconnected:
            self.disconnect(conn, channel)

    async def broadcast_to_type(self, connection_type: str, message: dict):
        """Рассылает сообщение всем подключённым указанного типа."""
        if connection_type not in self.connections_by_type:
            return
        
        disconnected = []
        for connection in self.connections_by_type[connection_type]:
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)
        
        for conn in disconnected:
            for channel, connections in self.active_connections.items():
                if conn in connections:
                    self.disconnect(conn, channel, connection_type)


manager = ConnectionManager()