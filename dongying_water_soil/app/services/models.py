from __future__ import annotations

import ipaddress
import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from cryptography.fernet import Fernet, InvalidToken

from app.database import Database, utc_now
from app.paths import ensure_data_layout

PROVIDERS = {
    "DeepSeek": "https://api.deepseek.com/v1",
    "通义千问": "https://dashscope.aliyuncs.com/compatible-mode/v1",
    "OpenAI": "https://api.openai.com/v1",
    "其他兼容接口": "https://",
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ModelService:
    def __init__(self, db: Database):
        self.db = db
        self.key_path = ensure_data_layout()["root"] / ".model_key"
        self.cipher = Fernet(self._load_key())

    def _load_key(self) -> bytes:
        if self.key_path.exists():
            self.key_path.chmod(0o600)
            return self.key_path.read_bytes().strip()
        key = Fernet.generate_key()
        self.key_path.write_bytes(key)
        self.key_path.chmod(0o600)
        return key

    @staticmethod
    def _validate_base_url(base_url: str) -> None:
        try:
            parsed = urlparse(base_url)
            hostname = parsed.hostname
        except ValueError as exc:
            raise ValueError("API地址格式无效") from exc
        if parsed.scheme not in {"http", "https"} or not parsed.netloc or not hostname:
            raise ValueError("API地址必须是有效的HTTP(S)地址")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError("API地址不得包含账号、密码、查询参数或片段")
        is_loopback = hostname == "localhost"
        try:
            is_loopback = is_loopback or ipaddress.ip_address(hostname).is_loopback
        except ValueError:
            pass
        if parsed.scheme == "http" and not is_loopback:
            raise ValueError("远程API必须使用HTTPS；HTTP仅允许用于本机回环地址，避免密钥和项目资料明文传输")

    @staticmethod
    def _open(request: urllib.request.Request, timeout: int):
        return urllib.request.build_opener(_NoRedirectHandler).open(request, timeout=timeout)

    def save(self, data: dict[str, Any], config_id: str | None = None) -> str:
        name = str(data.get("name", "")).strip()
        provider = str(data.get("provider", "")).strip()
        base_url = str(data.get("base_url", "")).strip().rstrip("/")
        model = str(data.get("model", "")).strip()
        if not all((name, provider, base_url, model)):
            raise ValueError("配置名称、供应商、API地址和模型名称均为必填")
        self._validate_base_url(base_url)
        record = {
            "name": name, "provider": provider, "base_url": base_url, "model": model,
            "task_type": data.get("task_type", "项目诊断"),
            "timeout": int(data.get("timeout", 60)),
            "is_default": 1 if data.get("is_default") else 0,
        }
        api_key = str(data.get("api_key", ""))
        if api_key:
            record["api_key_encrypted"] = self.cipher.encrypt(api_key.encode()).decode()
        if config_id:
            previous = self.db.get("model_configs", config_id)
            if not previous:
                raise ValueError("模型配置不存在")
            if not api_key:
                record["api_key_encrypted"] = previous["api_key_encrypted"]
            self.db.update("model_configs", config_id, record)
        else:
            config_id = self.db.insert("model_configs", {**record, "created_at": utc_now()})
        if record["is_default"]:
            self.db.execute(
                "UPDATE model_configs SET is_default = 0 WHERE task_type = ? AND id != ?",
                (record["task_type"], config_id),
            )
        self.db.log("保存模型配置", f"{provider} / {model}（未记录密钥）")
        return config_id

    def list(self) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT id, name, provider, base_url, model, task_type, timeout, is_default, created_at, "
            "CASE WHEN api_key_encrypted = '' THEN 0 ELSE 1 END AS has_key FROM model_configs ORDER BY created_at DESC"
        )

    def _connection(self, config_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        config = self.db.get("model_configs", config_id)
        if not config:
            raise ValueError("模型配置不存在")
        self._validate_base_url(config["base_url"])
        headers = {"Content-Type": "application/json", "User-Agent": "Dongying-Water-Soil/1.0"}
        if config["api_key_encrypted"]:
            try:
                key = self.cipher.decrypt(config["api_key_encrypted"].encode()).decode()
            except InvalidToken as exc:
                raise ValueError("API密钥无法解密，请重新录入") from exc
            headers["Authorization"] = f"Bearer {key}"
        return config, headers

    @staticmethod
    def _error(exc: Exception) -> str:
        if isinstance(exc, urllib.error.HTTPError):
            return f"接口返回HTTP {exc.code}；请检查地址、密钥和模型权限"
        if isinstance(exc, urllib.error.URLError):
            return f"网络连接失败：{exc.reason}"
        return str(exc)

    def test_connection(self, config_id: str) -> str:
        config, headers = self._connection(config_id)
        request = urllib.request.Request(config["base_url"] + "/models", headers=headers)
        try:
            with self._open(request, config["timeout"]) as response:
                return f"连通成功（HTTP {response.status}）；未发送任何项目资料；未跟随跨地址重定向"
        except Exception as exc:
            raise RuntimeError(self._error(exc)) from exc

    def chat(self, config_id: str, messages: list[dict[str, str]]) -> str:
        config, headers = self._connection(config_id)
        payload = json.dumps({"model": config["model"], "messages": messages, "temperature": 0.1}).encode()
        request = urllib.request.Request(config["base_url"] + "/chat/completions", data=payload, headers=headers)
        try:
            with self._open(request, config["timeout"]) as response:
                body = response.read(10_000_001)
            if len(body) > 10_000_000:
                raise ValueError("模型响应超过10MB安全上限，已停止读取")
            result = json.loads(body.decode())
            content = result["choices"][0]["message"]["content"]
            self.db.log("在线模型调用完成", f"{config['provider']} / {config['model']}；未记录项目正文")
            return content
        except Exception as exc:
            self.db.log("在线模型调用失败", f"{config['provider']} / {config['model']}：{self._error(exc)}")
            raise RuntimeError(self._error(exc)) from exc
