from dataclasses import dataclass

import httpx

from app.core.config import settings


class FeishuAuthError(RuntimeError):
    pass


@dataclass(frozen=True)
class FeishuIdentity:
    open_id: str
    union_id: str | None = None
    name: str | None = None


def feishu_oauth_ready() -> bool:
    return bool(
        settings.feishu_app_id
        and settings.feishu_app_secret
        and settings.feishu_oauth_redirect_uri
    )


def exchange_feishu_authorization_code(
    code: str,
    *,
    client: httpx.Client | None = None,
) -> FeishuIdentity:
    if not feishu_oauth_ready():
        raise FeishuAuthError("飞书免登配置尚未完成。")
    if not code.strip():
        raise FeishuAuthError("飞书授权码不能为空。")

    owns_client = client is None
    http_client = client or httpx.Client(timeout=10.0)
    try:
        token_response = http_client.post(
            f"{settings.feishu_api_base_url.rstrip('/')}/open-apis/authen/v2/oauth/token",
            json={
                "grant_type": "authorization_code",
                "client_id": settings.feishu_app_id,
                "client_secret": settings.feishu_app_secret,
                "code": code,
                "redirect_uri": settings.feishu_oauth_redirect_uri,
            },
        )
        token_response.raise_for_status()
        token_payload = token_response.json()
        if token_payload.get("code") != 0 or not token_payload.get("access_token"):
            raise FeishuAuthError("飞书授权码无效或已经使用，请重新发起登录。")

        user_response = http_client.get(
            f"{settings.feishu_api_base_url.rstrip('/')}/open-apis/authen/v1/user_info",
            headers={"Authorization": f"Bearer {token_payload['access_token']}"},
        )
        user_response.raise_for_status()
        user_payload = user_response.json()
        user_data = user_payload.get("data") or {}
        if user_payload.get("code") != 0 or not user_data.get("open_id"):
            raise FeishuAuthError("未能从飞书取得当前用户身份。")
        return FeishuIdentity(
            open_id=str(user_data["open_id"]),
            union_id=str(user_data["union_id"]) if user_data.get("union_id") else None,
            name=str(user_data["name"]) if user_data.get("name") else None,
        )
    except httpx.HTTPError as exc:
        raise FeishuAuthError("飞书授权服务暂时不可用，请稍后重试。") from exc
    finally:
        if owns_client:
            http_client.close()
