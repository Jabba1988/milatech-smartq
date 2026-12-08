from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.core.websocket_manager import manager

router = APIRouter()


@router.websocket("/ws/board")
async def board_websocket(websocket: WebSocket):
    """
    WebSocket для табло вызова.
    Табло подключается и получает обновления в реальном времени:
    - ticket_called: вызван новый пациент
    - service_started: начато обслуживание
    - service_completed: завершено обслуживание
    - queue_update: обновлено состояние очереди
    """
    await manager.connect(websocket, channel="board", connection_type="board")
    
    # Отправляем начальное состояние
    from app.db.session import AsyncSessionLocal
    from app.services.queue_service import get_queue_state
    
    async with AsyncSessionLocal() as db:
        state = await get_queue_state(db)
        await websocket.send_json({
            "type": "initial_state",
            "data": state,
        })
    
    try:
        while True:
            # Держим соединение открытым
            # Клиент может отправлять ping для проверки связи
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        manager.disconnect(websocket, channel="board", connection_type="board")