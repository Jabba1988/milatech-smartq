from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    PROJECT_NAME: str = "МилаТех МИС"
    VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str
    REDIS_URL: str
    SECRET_KEY: str

    # Производительность (п. 29 ТЗ)
    SLOW_QUERY_THRESHOLD_MS: int = 2000

    class Config:
        env_file = ".env"
        case_sensitive = True


settings = Settings()