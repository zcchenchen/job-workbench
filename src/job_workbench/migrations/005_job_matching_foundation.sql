CREATE TABLE job_match_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER NOT NULL,
    job_version_id INTEGER NOT NULL,
    jd_structure_version_id INTEGER NOT NULL,
    profile_id INTEGER NOT NULL,
    profile_snapshot_hash TEXT NOT NULL,
    version_number INTEGER NOT NULL CHECK (version_number >= 1),
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'confirmed', 'outdated', 'archived')),
    recommendation_status TEXT NOT NULL DEFAULT 'pending'
        CHECK (recommendation_status IN (
            'strongly_recommend', 'recommend', 'consider',
            'cautious', 'not_recommend', 'pending'
        )),
    application_priority TEXT NOT NULL DEFAULT 'pending'
        CHECK (application_priority IN ('P0', 'P1', 'P2', 'P3', 'pending')),
    summary_notes TEXT NOT NULL DEFAULT '',
    is_current INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    confirmed_at TEXT,
    superseded_at TEXT,
    archived_at TEXT,
    FOREIGN KEY (job_id) REFERENCES job_descriptions(id) ON DELETE CASCADE,
    FOREIGN KEY (job_version_id) REFERENCES job_description_versions(id) ON DELETE CASCADE,
    FOREIGN KEY (jd_structure_version_id) REFERENCES job_structure_versions(id) ON DELETE CASCADE,
    FOREIGN KEY (profile_id) REFERENCES candidate_profiles(id) ON DELETE RESTRICT,
    UNIQUE (job_id, version_number),
        CHECK (
            (status = 'draft' AND confirmed_at IS NULL)
            OR (status = 'confirmed' AND confirmed_at IS NOT NULL)
            OR status IN ('outdated', 'archived')
        )
);

CREATE UNIQUE INDEX ux_job_match_versions_current
ON job_match_versions(job_id)
WHERE is_current = 1 AND archived_at IS NULL;

CREATE INDEX ix_job_match_versions_inputs
ON job_match_versions(job_id, job_version_id, jd_structure_version_id, profile_id);

CREATE TABLE job_requirement_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_version_id INTEGER NOT NULL,
    requirement_id INTEGER NOT NULL,
    match_status TEXT NOT NULL DEFAULT 'unverified'
        CHECK (match_status IN ('matched', 'partial', 'gap', 'unverified', 'not_applicable')),
    risk_level TEXT NOT NULL DEFAULT 'medium'
        CHECK (risk_level IN ('low', 'medium', 'high', 'critical')),
    evidence_summary TEXT NOT NULL DEFAULT '',
    resume_strategy TEXT NOT NULL DEFAULT 'pending'
        CHECK (resume_strategy IN ('strengthen', 'keep', 'downplay', 'omit', 'pending')),
    resume_strategy_note TEXT NOT NULL DEFAULT '',
    interview_strategy TEXT NOT NULL DEFAULT 'normal'
        CHECK (interview_strategy IN (
            'focus', 'normal', 'overview', 'disclose_gap', 'not_applicable'
        )),
    interview_strategy_note TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    user_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (user_confirmed IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (match_version_id) REFERENCES job_match_versions(id) ON DELETE CASCADE,
    FOREIGN KEY (requirement_id) REFERENCES job_requirements(id) ON DELETE RESTRICT,
    UNIQUE (match_version_id, requirement_id)
);

CREATE INDEX ix_job_requirement_matches_version
ON job_requirement_matches(match_version_id, match_status, risk_level);

CREATE TABLE requirement_evidence_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    requirement_match_id INTEGER NOT NULL,
    evidence_type TEXT NOT NULL
        CHECK (evidence_type IN (
            'experience', 'project', 'skill', 'skill_evidence', 'source_document'
        )),
    experience_id INTEGER,
    project_id INTEGER,
    skill_id INTEGER,
    skill_evidence_id INTEGER,
    source_document_id INTEGER,
    relevance TEXT NOT NULL DEFAULT 'medium'
        CHECK (relevance IN ('low', 'medium', 'high')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (requirement_match_id) REFERENCES job_requirement_matches(id) ON DELETE CASCADE,
    FOREIGN KEY (experience_id) REFERENCES experiences(id) ON DELETE RESTRICT,
    FOREIGN KEY (project_id) REFERENCES projects(id) ON DELETE RESTRICT,
    FOREIGN KEY (skill_id) REFERENCES skills(id) ON DELETE RESTRICT,
    FOREIGN KEY (skill_evidence_id) REFERENCES skill_evidence(id) ON DELETE RESTRICT,
    FOREIGN KEY (source_document_id) REFERENCES source_documents(id) ON DELETE RESTRICT,
    CHECK (
        (experience_id IS NOT NULL)
        + (project_id IS NOT NULL)
        + (skill_id IS NOT NULL)
        + (skill_evidence_id IS NOT NULL)
        + (source_document_id IS NOT NULL) = 1
    ),
    CHECK (
        (evidence_type = 'experience' AND experience_id IS NOT NULL)
        OR (evidence_type = 'project' AND project_id IS NOT NULL)
        OR (evidence_type = 'skill' AND skill_id IS NOT NULL)
        OR (evidence_type = 'skill_evidence' AND skill_evidence_id IS NOT NULL)
        OR (evidence_type = 'source_document' AND source_document_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX ux_requirement_evidence_experience
ON requirement_evidence_links(requirement_match_id, experience_id)
WHERE evidence_type = 'experience';

CREATE UNIQUE INDEX ux_requirement_evidence_project
ON requirement_evidence_links(requirement_match_id, project_id)
WHERE evidence_type = 'project';

CREATE UNIQUE INDEX ux_requirement_evidence_skill
ON requirement_evidence_links(requirement_match_id, skill_id)
WHERE evidence_type = 'skill';

CREATE UNIQUE INDEX ux_requirement_evidence_skill_evidence
ON requirement_evidence_links(requirement_match_id, skill_evidence_id)
WHERE evidence_type = 'skill_evidence';

CREATE UNIQUE INDEX ux_requirement_evidence_document
ON requirement_evidence_links(requirement_match_id, source_document_id)
WHERE evidence_type = 'source_document';

CREATE TRIGGER trg_match_version_inputs_insert
BEFORE INSERT ON job_match_versions
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM job_structure_versions s
        WHERE s.id = NEW.jd_structure_version_id
          AND s.job_id = NEW.job_id
          AND s.job_version_id = NEW.job_version_id
          AND s.confirmation_status = 'confirmed'
          AND s.archived_at IS NULL
    ) THEN RAISE(ABORT, 'invalid_match_version_inputs') END;
END;

CREATE TRIGGER trg_match_version_inputs_update
BEFORE UPDATE OF job_id, job_version_id, jd_structure_version_id ON job_match_versions
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM job_structure_versions s
        WHERE s.id = NEW.jd_structure_version_id
          AND s.job_id = NEW.job_id
          AND s.job_version_id = NEW.job_version_id
          AND s.confirmation_status = 'confirmed'
          AND s.archived_at IS NULL
    ) THEN RAISE(ABORT, 'invalid_match_version_inputs') END;
END;

CREATE TRIGGER trg_requirement_match_scope_insert
BEFORE INSERT ON job_requirement_matches
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM job_requirements r
        JOIN job_match_versions m
          ON m.id = NEW.match_version_id
         AND m.jd_structure_version_id = r.structure_version_id
        WHERE r.id = NEW.requirement_id
          AND r.archived_at IS NULL
          AND r.confirmation_status = 'confirmed'
    ) THEN RAISE(ABORT, 'requirement_outside_match_structure') END;
END;

CREATE TRIGGER trg_requirement_match_scope_update
BEFORE UPDATE OF match_version_id, requirement_id ON job_requirement_matches
BEGIN
    SELECT CASE WHEN NOT EXISTS (
        SELECT 1
        FROM job_requirements r
        JOIN job_match_versions m
          ON m.id = NEW.match_version_id
         AND m.jd_structure_version_id = r.structure_version_id
        WHERE r.id = NEW.requirement_id
          AND r.archived_at IS NULL
          AND r.confirmation_status = 'confirmed'
    ) THEN RAISE(ABORT, 'requirement_outside_match_structure') END;
END;

CREATE TRIGGER trg_requirement_evidence_profile_insert
BEFORE INSERT ON requirement_evidence_links
BEGIN
    SELECT CASE
        WHEN NEW.evidence_type = 'experience' AND NOT EXISTS (
            SELECT 1 FROM experiences e
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE e.id = NEW.experience_id AND e.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'project' AND NOT EXISTS (
            SELECT 1 FROM projects p
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE p.id = NEW.project_id AND p.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'skill' AND NOT EXISTS (
            SELECT 1 FROM skills s
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE s.id = NEW.skill_id AND s.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'skill_evidence' AND NOT EXISTS (
            SELECT 1 FROM skill_evidence se
            JOIN skills s ON s.id = se.skill_id
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE se.id = NEW.skill_evidence_id AND s.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'source_document' AND NOT EXISTS (
            SELECT 1 FROM source_documents d
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE d.id = NEW.source_document_id AND d.profile_id = mv.profile_id
              AND d.document_type != 'job_description'
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
    END;
END;

CREATE TRIGGER trg_requirement_evidence_profile_update
BEFORE UPDATE OF evidence_type, experience_id, project_id, skill_id,
                 skill_evidence_id, source_document_id, requirement_match_id
ON requirement_evidence_links
BEGIN
    SELECT CASE
        WHEN NEW.evidence_type = 'experience' AND NOT EXISTS (
            SELECT 1 FROM experiences e
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE e.id = NEW.experience_id AND e.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'project' AND NOT EXISTS (
            SELECT 1 FROM projects p
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE p.id = NEW.project_id AND p.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'skill' AND NOT EXISTS (
            SELECT 1 FROM skills s
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE s.id = NEW.skill_id AND s.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'skill_evidence' AND NOT EXISTS (
            SELECT 1 FROM skill_evidence se
            JOIN skills s ON s.id = se.skill_id
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE se.id = NEW.skill_evidence_id AND s.profile_id = mv.profile_id
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
        WHEN NEW.evidence_type = 'source_document' AND NOT EXISTS (
            SELECT 1 FROM source_documents d
            JOIN job_requirement_matches rm ON rm.id = NEW.requirement_match_id
            JOIN job_match_versions mv ON mv.id = rm.match_version_id
            WHERE d.id = NEW.source_document_id AND d.profile_id = mv.profile_id
              AND d.document_type != 'job_description'
        ) THEN RAISE(ABORT, 'evidence_outside_match_profile')
    END;
END;
