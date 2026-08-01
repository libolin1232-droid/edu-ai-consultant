from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "教培咨询师AI转化助手"
    app_env: str = "development"
    app_debug: bool = True
    api_v1_prefix: str = "/api/v1"
    app_public_base_url: str | None = None
    secret_key: str = "change-me"
    access_token_expire_minutes: int = 1440
    database_url: str = "sqlite:///./local.db"
    feishu_app_id: str | None = None
    feishu_app_secret: str | None = None
    feishu_notification_mode: str = "preview"
    feishu_calendar_mode: str = "disabled"
    feishu_bitable_mode: str = "disabled"
    feishu_calendar_name: str = "教培咨询正式邀约"
    feishu_appointment_duration_minutes: int = 60
    feishu_api_base_url: str = "https://open.feishu.cn"
    feishu_oauth_redirect_uri: str | None = None
    feishu_oauth_authorize_url: str = "https://accounts.feishu.cn/open-apis/authen/v1/authorize"
    feishu_direct_login_enabled: bool = False
    ai_model_provider: str = "disabled"
    ai_model_name: str | None = None
    ai_model_timeout_seconds: float = 8.0
    ai_import_mapping_timeout_seconds: float = 20.0
    ai_prompt_version: str = "followup-advice-v1"
    ai_model_retry_cooldown_seconds: int = 20
    ai_model_daily_request_limit: int = 60
    ai_model_daily_token_limit: int = 100000
    moonshot_api_key: str | None = None
    moonshot_api_base_url: str = "https://api.moonshot.cn/v1"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = Settings()
