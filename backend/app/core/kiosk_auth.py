from fastapi import Depends, HTTPException, status, Header
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_db
from app.models.device import KioskDevice


async def get_kiosk_device(
    x_kiosk_api_key: str = Header(..., alias="X-Kiosk-API-Key"),
    db: AsyncSession = Depends(get_db),
) -> KioskDevice:
    """Аутентификация киоска по API-ключу в заголовке."""
    result = await db.execute(
        select(KioskDevice).where(KioskDevice.api_key == x_kiosk_api_key)
    )
    device = result.scalar_one_or_none()

    if not device or not device.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Недействительный API-ключ киоска",
        )

    # Обновляем last_seen
    from datetime import datetime, timezone
    device.last_seen_at = datetime.now(timezone.utc)
    await db.commit()

    return device