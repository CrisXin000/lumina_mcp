"""HTTP client for a locally running Lumina Studio FastAPI."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence
from urllib.parse import quote, urlparse

import httpx

log = logging.getLogger("lumina_studio_mcp")

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_TIMEOUT = 30.0
DEFAULT_LONG_TIMEOUT = 600.0
ASYNC_HEADER = "X-Lumina-Async"
JOB_HEADER = "X-Lumina-Job"
START_API_HINT = (
    "无法连接本机 Lumina Studio API（{base_url}）。"
    "请先在已安装的 Lumina Studio 仓库根目录启动 API："
    "python api_server.py"
    "（较新版本可用环境变量 LUMINA_API_HOST / LUMINA_API_PORT，"
    "较旧版本可用 LUMINA_HOST；默认端口 8000）。"
    "确认服务起来后再重试本工具。"
)


class LuminaAPIError(Exception):
    """Readable failure talking to the Lumina Studio API."""

    def __init__(self, message: str, *, status_code: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"ok": False, "error": str(self)}
        if self.status_code is not None:
            payload["status_code"] = self.status_code
        if self.body is not None:
            payload["body"] = self.body
        return payload


def resolve_base_url(explicit: str | None = None) -> str:
    """Resolve the Lumina API base URL from an argument or environment.

    Preferred: ``LUMINA_API_BASE_URL`` (full URL, default http://127.0.0.1:8000).
    Fallback: host from ``LUMINA_API_HOST`` or ``LUMINA_HOST``, port from
    ``LUMINA_API_PORT`` (default 8000). A bind address of ``0.0.0.0`` is
    rewritten to ``127.0.0.1`` because that is what the server listens on,
    not a usable client address.
    """

    if explicit:
        return _normalize_base_url(explicit)

    raw = os.environ.get("LUMINA_API_BASE_URL", "").strip()
    if raw:
        return _normalize_base_url(raw)

    host = (
        os.environ.get("LUMINA_API_HOST")
        or os.environ.get("LUMINA_HOST")
        or "127.0.0.1"
    ).strip() or "127.0.0.1"
    if host in {"0.0.0.0", "::", "[::]"}:
        host = "127.0.0.1"
    port = os.environ.get("LUMINA_API_PORT", "8000").strip() or "8000"
    return _normalize_base_url(f"http://{host}:{port}")


def resolve_timeout(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise LuminaAPIError(f"环境变量 {name} 必须是数字，当前为 {raw!r}") from exc
    if value <= 0:
        raise LuminaAPIError(f"环境变量 {name} 必须大于 0，当前为 {raw}")
    return value


def _normalize_base_url(url: str) -> str:
    url = url.strip().rstrip("/")
    if not url.startswith(("http://", "https://")):
        url = "http://" + url
    return url


def _format_api_detail(body: Any) -> str:
    if body is None:
        return ""
    if isinstance(body, str):
        return body
    if isinstance(body, Mapping):
        detail = body.get("detail", body)
        if isinstance(detail, str):
            return detail
        try:
            return json.dumps(detail, ensure_ascii=False)
        except TypeError:
            return str(detail)
    try:
        return json.dumps(body, ensure_ascii=False)
    except TypeError:
        return str(body)


def _encode_path_segment(value: str) -> str:
    return quote(str(value), safe="")


class LuminaClient:
    """Thin HTTP wrapper around the official Lumina Studio REST API."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        timeout: float | None = None,
        long_timeout: float | None = None,
        use_async_jobs: bool | None = None,
    ) -> None:
        self.base_url = resolve_base_url(base_url)
        self.timeout = timeout if timeout is not None else resolve_timeout(
            "LUMINA_API_TIMEOUT", DEFAULT_TIMEOUT
        )
        self.long_timeout = long_timeout if long_timeout is not None else resolve_timeout(
            "LUMINA_API_LONG_TIMEOUT", DEFAULT_LONG_TIMEOUT
        )
        if use_async_jobs is None:
            flag = os.environ.get("LUMINA_API_ASYNC", "1").strip().lower()
            self.use_async_jobs = flag not in {"0", "false", "no", "off"}
        else:
            self.use_async_jobs = use_async_jobs
        self._client = httpx.Client(
            base_url=self.base_url,
            timeout=httpx.Timeout(self.timeout, connect=min(10.0, self.timeout)),
            follow_redirects=True,
        )

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> "LuminaClient":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Low-level request helpers
    # ------------------------------------------------------------------

    def request(
        self,
        method: str,
        path: str,
        *,
        long_running: bool = False,
        **kwargs: Any,
    ) -> httpx.Response:
        timeout = self.long_timeout if long_running else self.timeout
        headers = dict(kwargs.pop("headers", None) or {})
        if long_running and self.use_async_jobs and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}:
            headers.setdefault(ASYNC_HEADER, "1")
        try:
            response = self._client.request(
                method,
                path,
                timeout=timeout,
                headers=headers,
                **kwargs,
            )
        except httpx.ConnectError as exc:
            raise LuminaAPIError(START_API_HINT.format(base_url=self.base_url)) from exc
        except httpx.ConnectTimeout as exc:
            raise LuminaAPIError(START_API_HINT.format(base_url=self.base_url)) from exc
        except httpx.TimeoutException as exc:
            raise LuminaAPIError(
                f"请求 Lumina Studio API 超时（{method} {path}，等待 {timeout:.0f}s）。"
                f"目标：{self.base_url}。生成/预览/批量转换可能较久，可用 LUMINA_API_LONG_TIMEOUT 调大超时。"
            ) from exc
        except httpx.HTTPError as exc:
            raise LuminaAPIError(
                f"请求 Lumina Studio API 失败：{exc}。目标：{self.base_url}。"
                f"若服务未启动，请先运行 python api_server.py。"
            ) from exc

        if response.status_code == 202 and self.use_async_jobs:
            response = self._poll_job(response, timeout=timeout)
        return self._raise_http(response)

    def request_json(
        self,
        method: str,
        path: str,
        *,
        long_running: bool = False,
        **kwargs: Any,
    ) -> Any:
        response = self.request(method, path, long_running=long_running, **kwargs)
        return self._decode_json(response)

    def get_json(self, path: str, **kwargs: Any) -> Any:
        return self.request_json("GET", path, **kwargs)

    def post_json(self, path: str, payload: Mapping[str, Any], *, long_running: bool = False) -> Any:
        return self.request_json("POST", path, json=dict(payload), long_running=long_running)

    def post_multipart(
        self,
        path: str,
        *,
        fields: Mapping[str, Any] | None = None,
        files: Sequence[tuple[str, tuple[str, bytes, str]]] | None = None,
        long_running: bool = True,
    ) -> Any:
        data = _build_form_data(fields or {})
        response = self.request(
            "POST",
            path,
            data=data,
            files=list(files or []),
            long_running=long_running,
        )
        return self._decode_json(response)

    def download(self, url_or_path: str, dest: str | Path) -> dict[str, Any]:
        """Download a Lumina file URL (often /api/files/{file_id}) to a local path."""

        dest_path = Path(dest).expanduser()
        request_url = self._absolute_url(url_or_path)
        response = self.request("GET", request_url, long_running=False)
        if dest_path.exists() and dest_path.is_dir():
            filename = _filename_from_response(response, url_or_path)
            dest_path = dest_path / filename
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(response.content)
        return {
            "ok": True,
            "saved_path": str(dest_path.resolve()),
            "bytes": len(response.content),
            "content_type": response.headers.get("content-type"),
            "source_url": request_url,
        }

    # ------------------------------------------------------------------
    # Official endpoints
    # ------------------------------------------------------------------

    def health(self) -> Any:
        return self.get_json("/api/health")

    def list_luts(self) -> Any:
        return self.get_json("/api/lut/list")

    def lut_catalog(self) -> Any:
        return self.get_json("/api/lut/catalog")

    def lut_info(self, lut_name: str) -> Any:
        return self.get_json(f"/api/lut/{_encode_path_segment(lut_name)}/info")

    def lut_colors(self, lut_name: str, session_id: str | None = None) -> Any:
        params = {"session_id": session_id} if session_id else None
        return self.get_json(
            f"/api/lut/{_encode_path_segment(lut_name)}/colors",
            params=params,
        )

    def upload_lut(self, file_path: str | Path) -> Any:
        path = _require_file(file_path)
        content, content_type = _read_upload(path)
        return self.post_multipart(
            "/api/lut/upload",
            files=[("file", (path.name, content, content_type))],
            long_running=False,
        )

    def merge_luts(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/lut/merge", payload, long_running=False)

    def compare_luts(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/lut/compare", payload, long_running=False)

    def get_settings(self) -> Any:
        return self.get_json("/api/system/settings")

    def save_settings(self, settings: Mapping[str, Any]) -> Any:
        return self.post_json("/api/system/settings", settings, long_running=False)

    def list_printers(self) -> Any:
        return self.get_json("/api/system/printers")

    def convert_preview(
        self,
        image_path: str | Path,
        fields: Mapping[str, Any],
        *,
        project_lut: str | Path | None = None,
        project_materials: str | Path | None = None,
        project_editor: str | Path | None = None,
    ) -> Any:
        files = _collect_named_files(
            [
                ("image", image_path, True),
                ("project_lut", project_lut, False),
                ("project_materials", project_materials, False),
                ("project_editor", project_editor, False),
            ]
        )
        return self.post_multipart("/api/convert/preview", fields=fields, files=files, long_running=True)

    def convert_generate(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/convert/generate", payload, long_running=True)

    def convert_batch(
        self,
        image_paths: Sequence[str | Path],
        fields: Mapping[str, Any],
        *,
        project_lut: str | Path | None = None,
        project_materials: str | Path | None = None,
    ) -> Any:
        if not image_paths:
            raise LuminaAPIError("convert_batch 需要至少一张本地图像（image_paths）。")
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        for item in image_paths:
            path = _require_file(item)
            content, content_type = _read_upload(path)
            files.append(("images", (path.name, content, content_type)))
        files.extend(
            _collect_named_files(
                [
                    ("project_lut", project_lut, False),
                    ("project_materials", project_materials, False),
                ]
            )
        )
        return self.post_multipart("/api/convert/batch", fields=fields, files=files, long_running=True)

    def replace_color(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/convert/replace-color", payload, long_running=False)

    def replace_colors_batch(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/convert/replace-colors-batch", payload, long_running=False)

    def merge_colors(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/convert/merge-colors", payload, long_running=False)

    def calibration_generate(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/calibration/generate", payload, long_running=True)

    def list_gradient_card_materials(self) -> Any:
        """Saved filament archives (GET /api/extractor/gradient-card-materials).

        Loopback clients that omit Origin are accepted by the official
        material-library guard. This is the local material library, not the
        calibration-board extractor.
        """

        return self.get_json("/api/extractor/gradient-card-materials")

    def extractor_extract(
        self,
        fields: Mapping[str, Any],
        *,
        image_path: str | Path | None = None,
    ) -> Any:
        files: list[tuple[str, tuple[str, bytes, str]]] = []
        if image_path:
            path = _require_file(image_path)
            content, content_type = _read_upload(path)
            files.append(("image", (path.name, content, content_type)))
        return self.post_multipart(
            "/api/extractor/extract",
            fields=fields,
            files=files or None,
            long_running=True,
        )

    def extractor_manual_fix(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/extractor/manual-fix", payload, long_running=False)

    def extractor_confirm_palette(self, payload: Mapping[str, Any]) -> Any:
        return self.post_json("/api/extractor/confirm-palette", payload, long_running=False)

    def extractor_install_lut(self, session_id: str) -> Any:
        sid = _encode_path_segment(session_id)
        return self.request_json(
            "POST",
            f"/api/extractor/{sid}/install-lut",
            long_running=False,
        )

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    def _poll_job(self, pending: httpx.Response, *, timeout: float) -> httpx.Response:
        job_id = pending.headers.get(JOB_HEADER)
        if not job_id:
            try:
                body = pending.json()
            except Exception:
                body = None
            if isinstance(body, Mapping):
                job_id = body.get("job_id")
        if not job_id:
            return pending

        deadline = time.monotonic() + timeout
        log.info("Lumina async job %s started; polling /api/jobs/%s", job_id, job_id)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LuminaAPIError(
                    f"异步任务 {job_id} 在 {timeout:.0f}s 内尚未完成。"
                    f"可用 LUMINA_API_LONG_TIMEOUT 调大等待时间。"
                )
            try:
                response = self._client.get(
                    f"/api/jobs/{job_id}",
                    timeout=min(max(remaining, 1.0), 30.0),
                )
            except httpx.ConnectError as exc:
                raise LuminaAPIError(START_API_HINT.format(base_url=self.base_url)) from exc
            except httpx.TimeoutException:
                continue
            if response.status_code == 202:
                continue
            return response

    def _raise_http(self, response: httpx.Response) -> httpx.Response:
        if response.is_success:
            return response
        body: Any
        try:
            body = response.json()
        except Exception:
            body = response.text[:4000] if response.text else None
        detail = _format_api_detail(body) or response.reason_phrase or "unknown error"
        raise LuminaAPIError(
            f"Lumina Studio API 返回 HTTP {response.status_code}：{detail}",
            status_code=response.status_code,
            body=body,
        )

    def _decode_json(self, response: httpx.Response) -> Any:
        if not response.content:
            return {"ok": True, "status_code": response.status_code}
        try:
            return response.json()
        except json.JSONDecodeError:
            return {
                "ok": True,
                "status_code": response.status_code,
                "content_type": response.headers.get("content-type"),
                "text": response.text[:4000],
            }

    def _absolute_url(self, url_or_path: str) -> str:
        value = url_or_path.strip()
        if value.startswith(("http://", "https://")):
            parsed = urlparse(value)
            base = urlparse(self.base_url)
            # If the API returned an absolute URL on the same host, reuse the path
            # so we still go through the configured base_url.
            if parsed.netloc == base.netloc or parsed.hostname in {"127.0.0.1", "localhost"}:
                return parsed.path + (f"?{parsed.query}" if parsed.query else "")
            return value
        if not value.startswith("/"):
            value = "/" + value
        return value


def maybe_download(client: LuminaClient, payload: Any, save_path: str | None, url_keys: Iterable[str]) -> Any:
    """If save_path is set, download the first present official URL field."""

    if not save_path or not isinstance(payload, Mapping):
        return payload
    url = None
    used_key = None
    for key in url_keys:
        candidate = payload.get(key)
        if isinstance(candidate, str) and candidate:
            url = candidate
            used_key = key
            break
    if not url:
        if isinstance(payload, dict):
            payload = dict(payload)
            payload["download_warning"] = (
                f"响应中没有可用的下载地址（查找字段：{', '.join(url_keys)}），未写入 {save_path}。"
            )
        return payload
    saved = client.download(url, save_path)
    result = dict(payload)
    result["saved_path"] = saved["saved_path"]
    result["saved_from"] = used_key
    result["saved_bytes"] = saved["bytes"]
    return result


def _build_form_data(fields: Mapping[str, Any]) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, bool):
            items.append((key, "true" if value else "false"))
        elif isinstance(value, (list, tuple)):
            for item in value:
                if item is None:
                    continue
                items.append((key, _form_scalar(item)))
        elif isinstance(value, Mapping):
            items.append((key, json.dumps(value, ensure_ascii=False)))
        else:
            items.append((key, _form_scalar(value)))
    return items


def _form_scalar(value: Any) -> str:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _require_file(path: str | Path) -> Path:
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise LuminaAPIError(f"本地文件不存在或不是普通文件：{file_path}")
    return file_path


def _read_upload(path: Path, *, max_bytes: int = 200 * 1024 * 1024) -> tuple[bytes, str]:
    size = path.stat().st_size
    if size > max_bytes:
        raise LuminaAPIError(f"文件过大（{size} 字节），拒绝上传：{path}")
    content = path.read_bytes()
    suffix = path.suffix.lower()
    mime = {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
        ".gif": "image/gif",
        ".bmp": "image/bmp",
        ".tif": "image/tiff",
        ".tiff": "image/tiff",
        ".svg": "image/svg+xml",
        ".npy": "application/octet-stream",
        ".npz": "application/octet-stream",
        ".json": "application/json",
        ".3mf": "application/vnd.ms-package.3dmanufacturing-3dmodel+xml",
        ".zip": "application/zip",
    }.get(suffix, "application/octet-stream")
    return content, mime


def _collect_named_files(
    entries: Sequence[tuple[str, str | Path | None, bool]],
) -> list[tuple[str, tuple[str, bytes, str]]]:
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    for field_name, raw_path, required in entries:
        if raw_path is None or raw_path == "":
            if required:
                raise LuminaAPIError(f"缺少必填本地文件参数：{field_name}")
            continue
        path = _require_file(raw_path)
        content, content_type = _read_upload(path)
        files.append((field_name, (path.name, content, content_type)))
    return files


def _filename_from_response(response: httpx.Response, url_or_path: str) -> str:
    disposition = response.headers.get("content-disposition") or ""
    if "filename=" in disposition:
        part = disposition.split("filename=", 1)[1].strip()
        if part.startswith(('"', "'")) and len(part) >= 2:
            part = part[1 : part.find(part[0], 1)]
        part = part.split(";", 1)[0].strip()
        if part:
            return Path(part).name
    parsed = urlparse(url_or_path)
    name = Path(parsed.path).name
    return name or "lumina-download"
