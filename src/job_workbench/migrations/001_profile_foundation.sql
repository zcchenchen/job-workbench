CREATE TABLE candidate_profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL DEFAULT '',
    phone TEXT NOT NULL DEFAULT '',
    email TEXT NOT NULL DEFAULT '',
    current_city TEXT NOT NULL DEFAULT '',
    years_of_experience REAL NOT NULL DEFAULT 0 CHECK (years_of_experience >= 0),
    highest_education TEXT NOT NULL DEFAULT '',
    major TEXT NOT NULL DEFAULT '',
    english_level TEXT NOT NULL DEFAULT '',
    job_search_status TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE career_preferences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL UNIQUE,
    target_roles TEXT NOT NULL DEFAULT '[]',
    target_cities TEXT NOT NULL DEFAULT '[]',
    expected_salary_min REAL,
    expected_salary_max REAL,
    work_schedule_preference TEXT NOT NULL DEFAULT '',
    company_type_preference TEXT NOT NULL DEFAULT '',
    accept_outsourcing INTEGER NOT NULL DEFAULT 0 CHECK (accept_outsourcing IN (0, 1)),
    accept_onsite INTEGER NOT NULL DEFAULT 0 CHECK (accept_onsite IN (0, 1)),
    accept_business_travel INTEGER NOT NULL DEFAULT 0 CHECK (accept_business_travel IN (0, 1)),
    technical_direction_preference TEXT NOT NULL DEFAULT '[]',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT,
    CHECK (
        expected_salary_min IS NULL
        OR expected_salary_max IS NULL
        OR expected_salary_min <= expected_salary_max
    )
);

CREATE TABLE experiences (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL,
    company_name TEXT NOT NULL,
    position TEXT NOT NULL,
    start_date TEXT NOT NULL,
    end_date TEXT,
    is_current INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0, 1)),
    responsibilities TEXT NOT NULL DEFAULT '',
    achievements TEXT NOT NULL DEFAULT '',
    business_domains TEXT NOT NULL DEFAULT '[]',
    fact_status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (fact_status IN ('confirmed', 'draft', 'disputed', 'archived')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT
);

CREATE TABLE projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL,
    experience_id INTEGER,
    project_name TEXT NOT NULL,
    role_name TEXT NOT NULL DEFAULT '',
    start_date TEXT NOT NULL,
    end_date TEXT,
    project_background TEXT NOT NULL DEFAULT '',
    responsibilities TEXT NOT NULL DEFAULT '',
    technologies TEXT NOT NULL DEFAULT '[]',
    business_domains TEXT NOT NULL DEFAULT '[]',
    achievements TEXT NOT NULL DEFAULT '',
    fact_status TEXT NOT NULL DEFAULT 'confirmed'
        CHECK (fact_status IN ('confirmed', 'draft', 'disputed', 'archived')),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT,
    FOREIGN KEY (experience_id) REFERENCES experiences(id) ON DELETE RESTRICT
);

CREATE TABLE skills (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL,
    skill_name TEXT NOT NULL,
    skill_category TEXT NOT NULL DEFAULT '',
    proficiency_level INTEGER NOT NULL DEFAULT 0 CHECK (proficiency_level BETWEEN 0 AND 5),
    last_used_at TEXT,
    has_real_project_usage INTEGER NOT NULL DEFAULT 0 CHECK (has_real_project_usage IN (0, 1)),
    evidence_status TEXT NOT NULL DEFAULT 'insufficient'
        CHECK (evidence_status IN ('insufficient', 'learning_only', 'credible')),
    confidence_level TEXT NOT NULL DEFAULT 'low'
        CHECK (confidence_level IN ('low', 'medium', 'high')),
    resume_allowed INTEGER NOT NULL DEFAULT 0 CHECK (resume_allowed IN (0, 1)),
    improvement_needed INTEGER NOT NULL DEFAULT 0 CHECK (improvement_needed IN (0, 1)),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX ux_skills_profile_name_active
ON skills(profile_id, lower(trim(skill_name)))
WHERE archived_at IS NULL;

CREATE TABLE source_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id INTEGER NOT NULL,
    document_type TEXT NOT NULL
        CHECK (document_type IN ('resume', 'job_description', 'project_material', 'certificate', 'other')),
    original_filename TEXT NOT NULL,
    stored_relative_path TEXT NOT NULL UNIQUE,
    file_extension TEXT NOT NULL DEFAULT '',
    file_size INTEGER NOT NULL CHECK (file_size >= 0),
    sha256 TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT,
    UNIQUE (profile_id, sha256)
);

CREATE TABLE skill_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    skill_id INTEGER NOT NULL,
    evidence_type TEXT NOT NULL
        CHECK (evidence_type IN (
            'work_experience',
            'project_experience',
            'source_document',
            'learning_practice',
            'user_confirmation'
        )),
    experience_id INTEGER,
    project_id INTEGER,
    source_document_id INTEGER,
    evidence_description TEXT NOT NULL,
    usage_context TEXT NOT NULL DEFAULT '',
    evidence_strength TEXT NOT NULL DEFAULT 'low'
        CHECK (evidence_strength IN ('low', 'medium', 'high')),
    user_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (user_confirmed IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    archived_at TEXT,
    FOREIGN KEY (skill_id) REFERENCES skills(id) ON DELETE RESTRICT,
    FOREIGN KEY (experience_id) REFERENCES experiences(id) ON DELETE RESTRICT,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE RESTRICT,
    FOREIGN KEY (source_document_id) REFERENCES source_documents(id) ON DELETE RESTRICT
);

CREATE TABLE content_evidence_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_document_id INTEGER NOT NULL,
    target_type TEXT NOT NULL
        CHECK (target_type IN ('experience', 'project', 'skill_evidence', 'fact_confirmation')),
    target_id INTEGER NOT NULL,
    relation_type TEXT NOT NULL DEFAULT 'supports',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (source_document_id) REFERENCES source_documents(id) ON DELETE RESTRICT,
    UNIQUE (source_document_id, target_type, target_id, relation_type)
);
