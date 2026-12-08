# МилаТех МИС

Единая цифровая система сопровождения пациента/работника предприятия.

## Быстрый старт

```bash
# 1. Поднять инфраструктуру
docker-compose up -d postgres redis

# 2. Подождать инициализации БД (~10 сек)
docker-compose logs -f postgres

# 3. Поднять бэкенд
docker-compose up -d backend

# 4. Применить миграции (первый раз)
docker-compose exec backend alembic upgrade head