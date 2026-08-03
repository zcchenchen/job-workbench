CREATE TABLE role_families (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT
);

CREATE UNIQUE INDEX ux_role_families_name
ON role_families(lower(trim(name)));

CREATE TABLE role_directions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role_family_id INTEGER NOT NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    display_order INTEGER NOT NULL DEFAULT 0,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (role_family_id) REFERENCES role_families(id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX ux_role_directions_family_name
ON role_directions(role_family_id, lower(trim(name)));

CREATE TABLE job_code_sequence (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_value INTEGER NOT NULL DEFAULT 0 CHECK (last_value >= 0),
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

INSERT INTO job_code_sequence(id, last_value) VALUES (1, 0);

CREATE TABLE job_descriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_code TEXT NOT NULL UNIQUE,
    job_title TEXT NOT NULL,
    company_name TEXT NOT NULL,
    city TEXT NOT NULL DEFAULT '',
    salary_text TEXT NOT NULL DEFAULT '',
    salary_min REAL,
    salary_max REAL,
    salary_period TEXT,
    role_family_id INTEGER NOT NULL,
    role_direction_id INTEGER,
    source_platform TEXT NOT NULL DEFAULT '',
    source_url TEXT NOT NULL DEFAULT '',
    raw_content TEXT NOT NULL DEFAULT '',
    normalized_content_hash TEXT,
    source_document_id INTEGER,
    interest_level INTEGER DEFAULT 3,
    management_status TEXT NOT NULL DEFAULT 'new'
        CHECK (management_status IN ('new', 'reviewing', 'target', 'paused', 'archived')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (role_family_id) REFERENCES role_families(id) ON DELETE RESTRICT,
    FOREIGN KEY (role_direction_id) REFERENCES role_directions(id) ON DELETE RESTRICT,
    FOREIGN KEY (source_document_id) REFERENCES source_documents(id) ON DELETE RESTRICT,
    CHECK (length(trim(job_title)) > 0),
    CHECK (length(trim(company_name)) > 0),
    CHECK (length(trim(raw_content)) > 0 OR source_document_id IS NOT NULL),
    CHECK (interest_level IS NULL OR interest_level BETWEEN 1 AND 5),
    CHECK (salary_min IS NULL OR salary_min >= 0),
    CHECK (salary_max IS NULL OR salary_max >= 0),
    CHECK (salary_min IS NULL OR salary_max IS NULL OR salary_min <= salary_max),
    CHECK (
        (management_status = 'archived' AND archived_at IS NOT NULL)
        OR (management_status != 'archived' AND archived_at IS NULL)
    )
);

CREATE INDEX ix_job_descriptions_created_at
ON job_descriptions(created_at DESC);

CREATE INDEX ix_job_descriptions_family_status
ON job_descriptions(role_family_id, management_status);

CREATE INDEX ix_job_descriptions_content_hash
ON job_descriptions(normalized_content_hash);

CREATE TABLE active_job_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    job_id INTEGER UNIQUE,
    activated_at TEXT,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (job_id) REFERENCES job_descriptions(id) ON DELETE RESTRICT,
    CHECK (
        (job_id IS NULL AND activated_at IS NULL)
        OR (job_id IS NOT NULL AND activated_at IS NOT NULL)
    )
);

INSERT INTO active_job_state(id, job_id, activated_at) VALUES (1, NULL, NULL);

CREATE TRIGGER trg_job_direction_family_insert
BEFORE INSERT ON job_descriptions
WHEN NEW.role_direction_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM role_directions
        WHERE id = NEW.role_direction_id
          AND role_family_id = NEW.role_family_id
          AND archived_at IS NULL
          AND is_active = 1
    ) THEN RAISE(ABORT, 'role_direction_family_mismatch') END;
END;

CREATE TRIGGER trg_job_direction_family_update
BEFORE UPDATE OF role_family_id, role_direction_id ON job_descriptions
WHEN NEW.role_direction_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM role_directions
        WHERE id = NEW.role_direction_id
          AND role_family_id = NEW.role_family_id
          AND archived_at IS NULL
          AND is_active = 1
    ) THEN RAISE(ABORT, 'role_direction_family_mismatch') END;
END;

CREATE TRIGGER trg_job_source_document_insert
BEFORE INSERT ON job_descriptions
WHEN NEW.source_document_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM source_documents
        WHERE id = NEW.source_document_id
          AND document_type = 'job_description'
          AND archived_at IS NULL
    ) THEN RAISE(ABORT, 'invalid_job_source_document') END;
END;

CREATE TRIGGER trg_job_source_document_update
BEFORE UPDATE OF source_document_id ON job_descriptions
WHEN NEW.source_document_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM source_documents
        WHERE id = NEW.source_document_id
          AND document_type = 'job_description'
          AND archived_at IS NULL
    ) THEN RAISE(ABORT, 'invalid_job_source_document') END;
END;

CREATE TRIGGER trg_active_job_must_be_available_insert
BEFORE INSERT ON active_job_state
WHEN NEW.job_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM job_descriptions
        WHERE id = NEW.job_id AND archived_at IS NULL
    ) THEN RAISE(ABORT, 'active_job_must_be_available') END;
END;

CREATE TRIGGER trg_active_job_must_be_available_update
BEFORE UPDATE OF job_id ON active_job_state
WHEN NEW.job_id IS NOT NULL
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1 FROM job_descriptions
        WHERE id = NEW.job_id AND archived_at IS NULL
    ) THEN RAISE(ABORT, 'active_job_must_be_available') END;
END;

INSERT INTO role_families(name, display_order) VALUES
    ('软件测试与质量', 10),
    ('自动化测试与测试开发', 20),
    ('AI测试与大模型评测', 30),
    ('数据质量', 40),
    ('金融与企业软件质量', 50),
    ('AI应用与FDE', 60),
    ('解决方案与实施交付', 70),
    ('业务分析与产品质量', 80),
    ('其他', 90);

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '高级测试工程师', 10 FROM role_families WHERE name = '软件测试与质量';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '自动化测试工程师', 10 FROM role_families WHERE name = '自动化测试与测试开发';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '测试开发工程师', 20 FROM role_families WHERE name = '自动化测试与测试开发';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, 'AI测试工程师', 10 FROM role_families WHERE name = 'AI测试与大模型评测';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '大模型评测工程师', 20 FROM role_families WHERE name = 'AI测试与大模型评测';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '数据质量工程师', 10 FROM role_families WHERE name = '数据质量';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, 'FDE/AI应用工程师', 10 FROM role_families WHERE name = 'AI应用与FDE';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '解决方案工程师', 10 FROM role_families WHERE name = '解决方案与实施交付';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '实施交付工程师', 20 FROM role_families WHERE name = '解决方案与实施交付';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '业务分析师', 10 FROM role_families WHERE name = '业务分析与产品质量';

INSERT INTO role_directions(role_family_id, name, display_order)
SELECT id, '产品质量工程师', 20 FROM role_families WHERE name = '业务分析与产品质量';
