from dataclasses import dataclass
import os
from integrations.ai_client import AIClient
from werkzeug.utils import secure_filename


class FileManagerError(Exception):
  """Raised when file validation, processing, or download lookup fails."""


@dataclass
class FileEntry:
  name: str
  output_name: str | None


class FileManager:

  def __init__(self, upload_base_dir: str, ai_client: AIClient) -> None:
    self.upload_base_dir = upload_base_dir
    self.ai_client = ai_client

  def user_upload_dir(self, user_id: int) -> str:
    return os.path.join(self.upload_base_dir, str(user_id))

  def user_processed_dir(self, user_id: int) -> str:
    return os.path.join(self.upload_base_dir, str(user_id), "processed")

  @staticmethod
  def output_filename_for(source_filename: str) -> str:
    stem, _ = os.path.splitext(source_filename)
    return f"{stem}_output.md"

  @staticmethod
  def sanitize_filename(filename: str) -> str:
    safe_name = secure_filename(filename)
    if not safe_name or safe_name != filename:
      raise FileManagerError("Invalid file name.")
    return safe_name

  def list_user_files(self, user_id: int) -> list[FileEntry]:
    upload_dir = self.user_upload_dir(user_id)
    processed_dir = self.user_processed_dir(user_id)

    if not os.path.isdir(upload_dir):
      return []

    names = sorted(
        f
        for f in os.listdir(upload_dir)
        if os.path.isfile(os.path.join(upload_dir, f))
    )

    entries: list[FileEntry] = []
    for fname in names:
      out_name = self.output_filename_for(fname)
      out_path = os.path.join(processed_dir, out_name)
      entries.append(
          FileEntry(
              name=fname,
              output_name=out_name if os.path.isfile(out_path) else None,
          )
      )
    return entries

  def save_uploaded_file(self, user_id: int, file_storage) -> str:
    if not file_storage or not file_storage.filename:
      raise FileManagerError("Please choose a file to upload.")

    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
      raise FileManagerError("Invalid file name.")

    user_dir = self.user_upload_dir(user_id)
    os.makedirs(user_dir, exist_ok=True)

    destination = os.path.join(user_dir, safe_name)
    file_storage.save(destination)
    return safe_name

  def process_user_file(self, user_id: int, filename: str) -> str:
    safe_name = self.sanitize_filename(filename)
    source_path = os.path.join(self.user_upload_dir(user_id), safe_name)

    if not os.path.isfile(source_path):
      raise FileManagerError("Uploaded file not found.")

    generated_content = self.ai_client.process_file_path(source_path)

    processed_dir = self.user_processed_dir(user_id)
    os.makedirs(processed_dir, exist_ok=True)

    out_name = self.output_filename_for(safe_name)
    out_path = os.path.join(processed_dir, out_name)

    with open(out_path, "w", encoding="utf-8") as f:
      f.write(generated_content)

    return out_name

  def resolve_download_file(
      self, user_id: int, output_filename: str
  ) -> tuple[str, str]:
    safe_out_name = self.sanitize_filename(output_filename)
    processed_dir = self.user_processed_dir(user_id)
    target_path = os.path.join(processed_dir, safe_out_name)

    if not os.path.isfile(target_path):
      raise FileManagerError("Generated file not found.")

    return processed_dir, safe_out_name

