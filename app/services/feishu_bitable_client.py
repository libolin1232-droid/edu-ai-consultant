import time
from collections.abc import Iterable

import httpx

from app.core.config import settings


RETRYABLE_FEISHU_CODES = {1254036, 1254290, 1254291}
WRITE_BATCH_SIZE = 500


class FeishuBitableError(RuntimeError):
    pass


def _chunks(items: list, size: int = WRITE_BATCH_SIZE) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


class FeishuBitableClient:
    def __init__(self) -> None:
        self.base_url = settings.feishu_api_base_url.rstrip("/")
        self._token: str | None = None

    def _tenant_access_token(self) -> str:
        if self._token:
            return self._token
        try:
            response = httpx.post(
                f"{self.base_url}/open-apis/auth/v3/tenant_access_token/internal",
                json={
                    "app_id": settings.feishu_app_id,
                    "app_secret": settings.feishu_app_secret,
                },
                timeout=10.0,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise FeishuBitableError("连接飞书鉴权接口失败。") from exc
        payload = response.json()
        if payload.get("code") != 0 or not payload.get("tenant_access_token"):
            raise FeishuBitableError(
                payload.get("msg") or "获取飞书 tenant_access_token 失败。"
            )
        self._token = str(payload["tenant_access_token"])
        return self._token

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
    ) -> dict:
        delays = (0.0, 0.4, 1.0, 2.0)
        for attempt, delay in enumerate(delays):
            if delay:
                time.sleep(delay)
            try:
                response = httpx.request(
                    method,
                    f"{self.base_url}{path}",
                    params=params,
                    json=json,
                    headers={"Authorization": f"Bearer {self._tenant_access_token()}"},
                    timeout=20.0,
                )
            except httpx.HTTPError as exc:
                if attempt < len(delays) - 1:
                    continue
                raise FeishuBitableError("连接飞书多维表格接口失败。") from exc
            try:
                payload = response.json()
            except ValueError as exc:
                response.raise_for_status()
                raise FeishuBitableError("飞书多维表格接口返回了无法解析的结果。") from exc
            code = int(payload.get("code", -1))
            if code in RETRYABLE_FEISHU_CODES and attempt < len(delays) - 1:
                continue
            if not response.is_success or code != 0:
                message = payload.get("msg") or f"飞书多维表格接口调用失败（{code}）。"
                raise FeishuBitableError(str(message))
            return payload
        raise FeishuBitableError("飞书多维表格接口重试后仍未成功。")

    def create_app(self, name: str) -> tuple[str, str]:
        payload = self._request(
            "POST",
            "/open-apis/bitable/v1/apps",
            json={"name": name[:255]},
        )
        app = payload.get("data", {}).get("app", {})
        app_token = app.get("app_token")
        if not app_token:
            raise FeishuBitableError("飞书未返回多维表格编号。")
        url = str(app.get("url") or self.app_url(str(app_token)))
        return str(app_token), url

    def get_app(self, app_token: str) -> dict:
        return self._request(
            "GET",
            f"/open-apis/bitable/v1/apps/{app_token}",
        ).get("data", {}).get("app", {})

    @staticmethod
    def app_url(app_token: str, table_id: str | None = None) -> str:
        suffix = f"?table={table_id}" if table_id else ""
        return f"https://www.feishu.cn/base/{app_token}{suffix}"

    def list_tables(self, app_token: str) -> list[dict]:
        items: list[dict] = []
        page_token: str | None = None
        while True:
            params = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            data = self._request(
                "GET",
                f"/open-apis/bitable/v1/apps/{app_token}/tables",
                params=params,
            ).get("data", {})
            items.extend(data.get("items") or [])
            if not data.get("has_more"):
                return items
            page_token = data.get("page_token")
            if not page_token:
                return items

    def create_table(self, app_token: str, name: str, primary_field: str) -> str:
        payload = self._request(
            "POST",
            f"/open-apis/bitable/v1/apps/{app_token}/tables",
            json={
                "table": {
                    "name": name,
                    "default_view_name": "表格",
                    "fields": [
                        {
                            "field_name": primary_field,
                            "type": 1,
                        }
                    ],
                }
            },
        )
        table_id = payload.get("data", {}).get("table_id")
        if not table_id:
            raise FeishuBitableError("飞书未返回数据表编号。")
        return str(table_id)

    def update_table_name(self, app_token: str, table_id: str, name: str) -> None:
        self._request(
            "PATCH",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}",
            json={"name": name},
        )

    def list_fields(self, app_token: str, table_id: str) -> list[dict]:
        items: list[dict] = []
        page_token: str | None = None
        while True:
            params = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            data = self._request(
                "GET",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
                params=params,
            ).get("data", {})
            items.extend(data.get("items") or [])
            if not data.get("has_more"):
                return items
            page_token = data.get("page_token")
            if not page_token:
                return items

    def update_primary_field(
        self,
        app_token: str,
        table_id: str,
        field_id: str,
        field_name: str,
    ) -> None:
        self._request(
            "PUT",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields/{field_id}",
            json={
                "field_name": field_name,
                "type": 1,
            },
        )

    def create_field(
        self,
        app_token: str,
        table_id: str,
        *,
        field_name: str,
        field_type: int,
        description: str,
    ) -> str:
        payload = self._request(
            "POST",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields",
            json={
                "field_name": field_name,
                "type": field_type,
                "description": {"disable_sync": True, "text": description[:1000]},
            },
        )
        field_id = payload.get("data", {}).get("field", {}).get("field_id")
        if not field_id:
            raise FeishuBitableError("飞书未返回字段编号。")
        return str(field_id)

    def delete_field(self, app_token: str, table_id: str, field_id: str) -> None:
        self._request(
            "DELETE",
            f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/fields/{field_id}",
        )

    def list_records(self, app_token: str, table_id: str) -> list[dict]:
        items: list[dict] = []
        page_token: str | None = None
        while True:
            params = {"page_size": 500}
            if page_token:
                params["page_token"] = page_token
            data = self._request(
                "GET",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records",
                params=params,
            ).get("data", {})
            items.extend(data.get("items") or [])
            if not data.get("has_more"):
                return items
            page_token = data.get("page_token")
            if not page_token:
                return items

    def batch_create_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
    ) -> None:
        for chunk in _chunks(records):
            self._request(
                "POST",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_create",
                json={"records": [{"fields": fields} for fields in chunk]},
            )

    def batch_update_records(
        self,
        app_token: str,
        table_id: str,
        records: list[dict],
    ) -> None:
        for chunk in _chunks(records):
            self._request(
                "POST",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_update",
                json={"records": chunk},
            )

    def batch_delete_records(
        self,
        app_token: str,
        table_id: str,
        record_ids: list[str],
    ) -> None:
        for chunk in _chunks(record_ids):
            self._request(
                "POST",
                f"/open-apis/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_delete",
                json={"records": chunk},
            )

    def add_view_collaborator(self, app_token: str, open_id: str) -> None:
        self._request(
            "POST",
            f"/open-apis/drive/v1/permissions/{app_token}/members",
            params={
                "type": "bitable",
                "need_notification": "false",
            },
            json={
                "member_type": "openid",
                "member_id": open_id,
                "perm": "view",
            },
        )
