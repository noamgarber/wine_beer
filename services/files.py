import os

from integrations.ai_client import AIClient
from models import Company, Project, ProjectFile, db
from werkzeug.utils import secure_filename


class FileManagerError(Exception):
  """Raised when file validation, processing, or lookup fails."""


class FileManager:

  def __init__(self, upload_base_dir: str, ai_client: AIClient) -> None:
    self.upload_base_dir = upload_base_dir
    self.ai_client = ai_client

  def project_dir(self, project_id: int) -> str:
    return os.path.join(
        self.upload_base_dir,
        "projects",
        str(project_id),
    )

  def project_processed_dir(self, project_id: int) -> str:
    return os.path.join(self.project_dir(project_id), "processed")

  def _project_file_is_inside(
      self, path: str, project_id: int, processed: bool = False
  ) -> bool:
    project = db.session.get(Project, project_id)
    roots = [self.project_dir(project_id)]
    if project is not None and project.creator_company_id:
      roots.append(
          os.path.join(
              self.upload_base_dir,
              project.creator_company_id,
              "projects",
              str(project_id),
          )
      )
    if processed:
      roots = [os.path.join(root, "processed") for root in roots]
    return any(self._path_is_inside(path, root) for root in roots)

  @staticmethod
  def _path_is_inside(path: str, root: str) -> bool:
    try:
      return os.path.commonpath(
          [os.path.realpath(path), os.path.realpath(root)]
      ) == os.path.realpath(root)
    except ValueError:
      return False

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

  @staticmethod
  def _company_project(company_id: str, project_id: int) -> Project | None:
    return Project.query.filter(
        Project.id == project_id,
        Project.companies.any(Company.id == company_id),
    ).first()

  def _company_project_file(
      self, company_id: str, project_id: int, file_id: int
  ) -> ProjectFile | None:
    return (
        ProjectFile.query.join(Project)
        .filter(
            ProjectFile.id == file_id,
            Project.id == project_id,
            Project.companies.any(Company.id == company_id),
        )
        .first()
    )

  def list_project_files(
      self, company_id: str, project_id: int
  ) -> list[ProjectFile]:
    if self._company_project(company_id, project_id) is None:
      raise FileManagerError("Project not found.")
    records = (
        ProjectFile.query.filter_by(project_id=project_id)
        .order_by(ProjectFile.created_at.asc(), ProjectFile.id.asc())
        .all()
    )
    return [
        record
        for record in records
        if self._project_file_is_inside(record.file_path, project_id)
        and os.path.isfile(record.file_path)
    ]

  def save_uploaded_file(
      self, company_id: str, project_id: int, file_storage
  ) -> ProjectFile:
    if self._company_project(company_id, project_id) is None:
      raise FileManagerError("Project not found.")
    if not file_storage or not file_storage.filename:
      raise FileManagerError("Please choose a file to upload.")

    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
      raise FileManagerError("Invalid file name.")

    existing = ProjectFile.query.filter_by(
        project_id=project_id, file_name=safe_name
    ).first()
    if existing:
      raise FileManagerError(
          "A file with this name already exists in the project."
      )

    project_dir = self.project_dir(project_id)
    destination = os.path.join(project_dir, safe_name)
    try:
      os.makedirs(project_dir, exist_ok=True)
      file_storage.save(destination)
    except OSError as exc:
      db.session.rollback()
      raise FileManagerError("Could not store the uploaded file.") from exc

    record = ProjectFile(
        project_id=project_id,
        file_name=safe_name,
        file_path=destination,
    )
    db.session.add(record)
    db.session.commit()
    return record

  def process_project_file(
      self, company_id: str, project_id: int, file_id: int
  ) -> tuple[ProjectFile, str]:
    if self._company_project(company_id, project_id) is None:
      raise FileManagerError("Project not found.")
    record = self._company_project_file(company_id, project_id, file_id)
    if (
        record is None
        or not self._project_file_is_inside(record.file_path, project_id)
        or not os.path.isfile(record.file_path)
    ):
      raise FileManagerError("File not found in this project.")

    generated_content = self.ai_client.process_file_path(record.file_path)

    processed_dir = self.project_processed_dir(project_id)
    out_path = os.path.join(
        processed_dir, self.output_filename_for(record.file_name)
    )
    try:
      os.makedirs(processed_dir, exist_ok=True)
      with open(out_path, "w", encoding="utf-8") as f:
        f.write(generated_content)
    except OSError as exc:
      raise FileManagerError("Could not store the processed file.") from exc

    record.processed_file_path = out_path
    db.session.commit()
    return record, generated_content

  def resolve_download_file(
      self, company_id: str, project_id: int, file_id: int
  ) -> tuple[str, str]:
    record = self._company_project_file(company_id, project_id, file_id)
    target_path = record.processed_file_path if record else None
    if (
        target_path
        and self._project_file_is_inside(
            target_path, project_id, processed=True
        )
        and os.path.isfile(target_path)
    ):
      return os.path.dirname(target_path), os.path.basename(target_path)
    raise FileManagerError("Processed file not found.")

  def resolve_source_file(
      self, company_id: str, project_id: int, file_id: int
  ) -> tuple[str, str]:
    record = self._company_project_file(company_id, project_id, file_id)
    source_path = record.file_path if record else None
    if (
        source_path
        and self._project_file_is_inside(source_path, project_id)
        and os.path.isfile(source_path)
    ):
      return os.path.dirname(source_path), os.path.basename(source_path)
    raise FileManagerError("Source file not found.")
