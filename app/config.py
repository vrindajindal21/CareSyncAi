import os
from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    PROJECT_NAME: str = "CareSync AI"
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = os.getenv("SECRET_KEY", "caresync-ai-insecure-secret-key-for-mca-development-only-replace-in-production")
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 24 hours
    
    # Storage settings
    UPLOAD_DIR: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "uploads")
    RENDER_DIR: str = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "renders")
    
    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite:///./caresync.db")
    
    # Processing limits
    MAX_UPLOAD_SIZE_BYTES: int = 10 * 1024 * 1024  # 10 MB limit
    ALLOWED_EXTENSIONS: list[str] = [".pdf", ".png", ".jpg", ".jpeg"]
    
    model_config = SettingsConfigDict(case_sensitive=True)

settings = Settings()

# Ensure directories exist
os.makedirs(settings.UPLOAD_DIR, exist_ok=True)
os.makedirs(settings.RENDER_DIR, exist_ok=True)
