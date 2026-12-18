# Data migration checklist

The application currently calls `db.create_all()` at startup. That creates
missing tables, but it does not add columns or constraints to existing tables.
Do not deploy the new models against an existing database until the schema and
data have been migrated.

## New ownership model

- `companies.id` is a UUID stored as a 36-character string and is the company
  primary key.
- Every user belongs to one company through the non-null `users.company_id`
  foreign key.
- Each company's initial account has the `Admin` role. The seeded roles are
  `Admin`, `IEP`, and `Remediator`.
- Every project belongs to a company through `projects.company_id`; projects
  are no longer owned by individual users.
- `project_files` associates each file with a project and stores its source
  path, processed output path, and optional processed report data. File names
  are unique within a project, not across the whole company.
- Existing project customer name and address data remain on `projects`.

## Browser migration endpoint

The app exposes `/admin/data-migration` for a one-time migration of an existing
file-based SQLite database. Set `DATA_MIGRATION_TOKEN` to a random secret of at
least 32 characters, deploy the updated app, and open that URL in a browser.
The GET displays a confirmation form; submitting the form sends a token-
protected POST that makes the changes. The GET itself does not mutate data.
After a successful run, remove `DATA_MIGRATION_TOKEN` from the environment and
restart the app so the endpoint is disabled.

The endpoint creates one `Default Company` with ID
`00000000-0000-0000-0000-000000000001`, assigns every existing user and project
to it, and promotes the lowest-ID existing user to `Admin`. It creates a
timestamped SQLite backup beside the database before migrating.

The endpoint copies existing project reports into the company/project file
layout and records them in `project_files`. It deliberately leaves old
user-level files under `<UPLOAD_BASE_DIR>/<user_id>` untouched; those files
will not appear in the new project file API. Back them up and assign/import
them into projects separately if they need to be retained in the application.

## What the migration changes

1. Back up the database and the entire configured `UPLOAD_BASE_DIR`. Keep the
   backup until the migrated data has been verified.
2. The browser endpoint maps all existing users to the single default company.
   The lowest-ID existing user is promoted to Admin. Users have one role, so
   this replaces that user's former role.
3. The endpoint applies the SQLite schema migration that:
   - creates `companies`;
   - inserts the chosen companies with UUID IDs;
   - adds `users.company_id` as a required company foreign key;
   - adds the foreign key and index for `users.company_id`;
   - adds `projects.company_id`, backfills it using the old project's owner
     user's company, and removes `projects.user_id`;
   - creates `project_files` with its project foreign key, source path,
     processed path, processed report data, and unique
     `(project_id, file_name)` constraint;
   - ensures the `Admin` role exists; and
   - makes both company foreign keys non-null after backfilling every row.
4. The endpoint migrates each existing project's report into a `project_files`
   row:
   - use the old `projects.report_file_name` as `file_name`;
   - move or copy the report from `projects.report_path` into the new project
     directory;
   - copy `projects.processed_report_json` into that file's processed report
     data; and
   - set `file_path` and set `processed_file_path` only if a processed output
     file actually exists. The old project workflow may have stored processed
     JSON without writing a separate output file.
   The new layout is:
   - source: `<UPLOAD_BASE_DIR>/<company_uuid>/projects/<project_id>/<file_name>`
   - processed output:
     `<UPLOAD_BASE_DIR>/<company_uuid>/projects/<project_id>/processed/<stem>_output.md`
5. Files uploaded through the old user-level file API are intentionally left
   in their old directories. They have no database records or project
   association, so they require a separate manual import if they are needed.
6. Resolve duplicate file names within each project before inserting rows.
   Rename the conflicting source and processed files, and store the final paths
   and names in the database.
7. Verify that every user and project has a valid company, the default Admin
   is assigned, all migrated project report paths exist, and there are no
   duplicate names within a project. Then deploy and verify project and
   project-file endpoints.
8. After verification, remove old user-scoped file directories only if the
   backup is safely retained and no database paths still point to them.

For a new empty database, the application creates the new tables and seeds the
roles automatically. The browser migration is for existing SQLite
installations; other database engines require a separate migration.
