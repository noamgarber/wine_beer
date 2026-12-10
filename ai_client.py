from dataclasses import dataclass
import json
import mimetypes
import os
import urllib.error
import urllib.request
import uuid


class AIClientError(Exception):
  """Raised when reading AI configuration or calling the AI API fails."""


@dataclass
class AIConfig:
  provider: str = "gemini"
  model: str = "gemini-2.5-flash"
  base_url: str = "https://generativelanguage.googleapis.com"
  api_key_file: str = "/root/src/wine_beer/config/gemini_api_key.txt"
  prompt_file: str = "/root/src/wine_beer/config/gemini_prompt.txt"
  timeout: int = 180

  @classmethod
  def from_file(cls, config_path: str, base_dir: str = "") -> "AIConfig":
    if not os.path.isfile(config_path):
      raise AIClientError(f"AI config file not found: {config_path}")

    try:
      with open(config_path, "r", encoding="utf-8") as f:
        raw = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
      raise AIClientError(f"Failed to parse AI config JSON: {exc}") from exc

    if not isinstance(raw, dict):
      raise AIClientError("AI config JSON must be an object.")

    def _resolve_path(path_val: str | None, fallback: str) -> str:
      chosen = (path_val or fallback).strip()
      if base_dir and not os.path.isabs(chosen):
        return os.path.join(base_dir, chosen)
      return chosen

    default_cfg = cls()
    return cls(
        provider=str(raw.get("provider", default_cfg.provider)).strip().lower(),
        model=str(raw.get("model", default_cfg.model)).strip(),
        base_url=str(raw.get("base_url", default_cfg.base_url)).strip(),
        api_key_file=_resolve_path(
            raw.get("api_key_file"), default_cfg.api_key_file
        ),
        prompt_file=_resolve_path(
            raw.get("prompt_file"), default_cfg.prompt_file
        ),
        timeout=int(raw.get("timeout", default_cfg.timeout)),
    )


class AIClient:

  def __init__(self, config: AIConfig) -> None:
    self.config = config
    if self.config.provider != "gemini":
      raise AIClientError(f"Unsupported AI provider: {self.config.provider}")

  def load_api_key(self) -> str:
    if not os.path.isfile(self.config.api_key_file):
      raise AIClientError(
          f"AI API key file not found: {self.config.api_key_file}"
      )
    with open(self.config.api_key_file, "r", encoding="utf-8") as f:
      api_key = f.read().strip()
    if not api_key:
      raise AIClientError("AI API key file is empty.")
    return api_key

  def load_prompt(self) -> str:
    if not os.path.isfile(self.config.prompt_file):
      raise AIClientError(f"AI prompt file not found: {self.config.prompt_file}")
    with open(self.config.prompt_file, "r", encoding="utf-8") as f:
      prompt = f.read().strip()
    if not prompt:
      raise AIClientError("AI prompt file is empty.")
    return prompt

  @staticmethod
  def _detect_mime_type(file_path: str) -> str:
    guessed, _ = mimetypes.guess_type(file_path)
    if guessed:
      return guessed
    if file_path.lower().endswith(".pdf"):
      return "application/pdf"
    return "application/octet-stream"

  def _upload_file(
      self, api_key: str, file_path: str, mime_type: str
  ) -> dict:
    file_size = os.path.getsize(file_path)
    display_name = os.path.basename(file_path)
    base_url = self.config.base_url.rstrip("/")
    init_url = f"{base_url}/upload/v1beta/files?key={api_key}"

    init_headers = {
        "Content-Type": "application/json",
        "X-Goog-Upload-Protocol": "resumable",
        "X-Goog-Upload-Command": "start",
        "X-Goog-Upload-Header-Content-Length": str(file_size),
        "X-Goog-Upload-Header-Content-Type": mime_type,
    }
    init_body = json.dumps({"file": {"display_name": display_name}}).encode(
        "utf-8"
    )

    init_req = urllib.request.Request(
        init_url, data=init_body, headers=init_headers, method="POST"
    )
    try:
      with urllib.request.urlopen(init_req, timeout=self.config.timeout) as resp:
        upload_url = resp.headers.get("X-Goog-Upload-URL")
    except urllib.error.HTTPError as exc:
      detail = exc.read().decode("utf-8", errors="replace")
      raise AIClientError(
          f"AI upload init failed ({exc.code}): {detail}"
      ) from exc
    except urllib.error.URLError as exc:
      raise AIClientError(
          f"Failed to reach AI upload API: {exc.reason}"
      ) from exc

    if not upload_url:
      raise AIClientError("AI upload API did not return an upload URL.")

    with open(file_path, "rb") as f:
      file_bytes = f.read()

    upload_headers = {
        "Content-Length": str(len(file_bytes)),
        "X-Goog-Upload-Offset": "0",
        "X-Goog-Upload-Command": "upload, finalize",
    }
    upload_req = urllib.request.Request(
        upload_url, data=file_bytes, headers=upload_headers, method="POST"
    )
    try:
      with urllib.request.urlopen(
          upload_req, timeout=self.config.timeout
      ) as resp:
        raw_upload = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
      detail = exc.read().decode("utf-8", errors="replace")
      raise AIClientError(
          f"AI file upload failed ({exc.code}): {detail}"
      ) from exc
    except urllib.error.URLError as exc:
      raise AIClientError(
          f"Failed during AI file upload: {exc.reason}"
      ) from exc

    try:
      uploaded = json.loads(raw_upload)
      file_info = uploaded.get("file", uploaded)
      if not file_info.get("uri"):
        raise AIClientError("AI upload response missing file URI.") from None
      return file_info
    except (KeyError, json.JSONDecodeError) as exc:
      raise AIClientError(
          "Invalid JSON response from AI file upload."
      ) from exc

  def _delete_remote_file(self, api_key: str, remote_name: str) -> None:
    if not remote_name:
      return
    base_url = self.config.base_url.rstrip("/")
    del_url = f"{base_url}/v1beta/{remote_name}?key={api_key}"
    req = urllib.request.Request(del_url, method="DELETE")
    try:
      with urllib.request.urlopen(req, timeout=30):
        pass
    except Exception:
      pass

  def process_file_path(self, file_path: str) -> str:
    if not os.path.isfile(file_path):
      raise AIClientError(f"Source file not found: {file_path}")

    api_key = self.load_api_key()
    prompt = self.load_prompt()
    mime_type = self._detect_mime_type(file_path)

    uploaded_file = self._upload_file(api_key, file_path, mime_type)
    remote_name = uploaded_file.get("name", "")
    file_uri = uploaded_file["uri"]

    try:
      base_url = self.config.base_url.rstrip("/")
      gen_url = (
          f"{base_url}/v1beta/models/{self.config.model}:generateContent?key={api_key}"
      )
      payload = {
          "contents": [{
              "parts": [
                  {"file_data": {"file_uri": file_uri, "mime_type": mime_type}},
                  {"text": prompt},
              ]
          }]
      }
      req = urllib.request.Request(
          gen_url,
          data=json.dumps(payload).encode("utf-8"),
          headers={
              "Content-Type": "application/json",
              "User-Agent": f"wine_beer-ai/{uuid.uuid4().hex[:8]}",
          },
          method="POST",
      )

      try:
        with urllib.request.urlopen(req, timeout=self.config.timeout) as resp:
          raw_body = resp.read().decode("utf-8")
      except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise AIClientError(
            f"AI generateContent HTTP {exc.code}: {detail}"
        ) from exc
      except urllib.error.URLError as exc:
        raise AIClientError(f"Failed to reach AI API: {exc.reason}") from exc

      try:
        data = json.loads(raw_body)
        candidates = data.get("candidates", [])
        parts = candidates[0]["content"]["parts"]
        texts = [p["text"] for p in parts if "text" in p]
        result = "\n".join(texts).strip()
        if not result:
          raise AIClientError("AI returned an empty text response.") from None
        return result
      except (KeyError, IndexError, json.JSONDecodeError) as exc:
        raise AIClientError(
            "Unexpected response structure from AI API."
        ) from exc
    finally:
      self._delete_remote_file(api_key, remote_name)
