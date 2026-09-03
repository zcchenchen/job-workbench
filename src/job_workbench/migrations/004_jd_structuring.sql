CREATE TABLE job_description_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    job_title TEXT NOT NULL,
    company_name TEXT NOT NULL,
    source_platform TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    raw_content TEXT NOT NULL DEFAULT '',
    normalized_content_hash TEXT,
    source_document_id INTEGER,
    change_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (job_id) REFERENCES job_descriptions(id) ON DELETE CASCADE,
    FOREIGN KEY (source_document_id) REFERENCES source_documents(id) ON DELETE RESTRICT,
    UNIQUE (job_id, version_number),
    CHECK (length(trim(raw_content)) > 0 OR source_document_id IS NOT NULL)
);

CREATE INDEX ix_job_description_versions_job
ON job_description_versions(job_id, version_number DESC);

CREATE TABLE job_structure_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    job_version_id INTEGER NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    change_reason TEXT NOT NULL DEFAULT '',
    content_origin TEXT NOT NULL DEFAULT 'user'
        CHECK (content_origin IN ('user', 'import', 'system', 'ai')),
    confirmation_status TEXT NOT NULL DEFAULT 'draft'
        CHECK (confirmation_status IN ('draft', 'confirmed', 'rejected')),
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    confirmed_at TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (job_id) REFERENCES job_descriptions(id) ON DELETE CASCADE,
    FOREIGN KEY (job_version_id) REFERENCES job_description_versions(id) ON DELETE CASCADE,
    UNIQUE (job_id, version_number),
    CHECK (
        (confirmation_status = 'confirmed' AND confirmed_at IS NOT NULL)
        OR (confirmation_status != 'confirmed' AND confirmed_at IS NULL)
    )
);

CREATE UNIQUE INDEX ux_job_structure_versions_current
ON job_structure_versions(job_id)
WHERE is_current = 1 AND archived_at IS NULL;

CREATE INDEX ix_job_structure_versions_job
ON job_structure_versions(job_id, version_number DESC);

CREATE TABLE job_requirements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    structure_version_id INTEGER NOT NULL,
    requirement_type TEXT NOT NULL
        CHECK (requirement_type IN (
            'responsibility', 'must_have', 'preferred', 'skill',
            'experience', 'education', 'domain', 'work_condition', 'other'
        )),
    original_text TEXT NOT NULL,
    structured_description TEXT NOT NULL DEFAULT '',
    importance TEXT NOT NULL DEFAULT 'medium'
        CHECK (importance IN ('critical', 'high', 'medium', 'low')),
    is_mandatory INTEGER NOT NULL DEFAULT 0 CHECK (is_mandatory IN (0, 1)),
    source_location TEXT NOT NULL DEFAULT '',
    confirmation_status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (confirmation_status IN ('pending', 'confirmed', 'rejected')),
    display_order INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (structure_version_id) REFERENCES job_structure_versions(id)
        ON DELETE CASCADE,
    CHECK (length(trim(original_text)) > 0)
);

CREATE INDEX ix_job_requirements_structure
ON job_requirements(structure_version_id, display_order, id);

CREATE INDEX ix_job_requirements_type
ON job_requirements(requirement_type, importance);

CREATE TRIGGER trg_structure_job_version_insert
BEFORE INSERT ON job_structure_versions
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM job_description_versions
        WHERE id = NEW.job_version_id AND job_id = NEW.job_id
    ) THEN RAISE(ABORT, 'structure_job_version_mismatch') END;
END;

CREATE TRIGGER trg_structure_job_version_update
BEFORE UPDATE OF job_id, job_version_id ON job_structure_versions
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM job_description_versions
        WHERE id = NEW.job_version_id AND job_id = NEW.job_id
    ) THEN RAISE(ABORT, 'structure_job_version_mismatch') END;
END;

INSERT INTO job_description_versions(
    job_id, version_number, job_title, company_name, source_platform,
    source_url, raw_content, normalized_content_hash, source_document_id,
    change_reason, created_at
)
SELECT
    id, 1, job_title, company_name, source_platform, source_url,
    raw_content, normalized_content_hash, source_document_id,
    '第四阶段B迁移时建立初始JD版本', created_at
FROM job_descriptions;
