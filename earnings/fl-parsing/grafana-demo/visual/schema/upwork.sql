-- The database's own schema (sqlite_master) as fl-curiosity 970b0eb creates it. A copy: do not edit by hand.

CREATE TABLE files (
    url TEXT PRIMARY KEY,            -- the media URL as the site gives it
    sha256 TEXT NOT NULL,            -- content hash; the file is <sha256>.<ext> beside the database
    path TEXT NOT NULL,              -- file name in the platform's files folder
    bytes INTEGER NOT NULL,
    content_type TEXT NOT NULL,
    downloaded_at TEXT NOT NULL      -- ISO 8601 UTC
) WITHOUT ROWID;

CREATE TABLE file_place (
    sha256 TEXT PRIMARY KEY,         -- files.sha256
    location TEXT NOT NULL CHECK(location IN ('local','outbox','cloud')),
                                     -- outbox: renamed for upload; cloud: uploaded
    path TEXT NOT NULL,              -- outbox and cloud: the placed path, the same in both,
                                     -- e.g. 'alice/gigs/logo-design-123/01-cover-0a1b2c3d.jpg'
    remote TEXT,                     -- cloud: the rclone folder of the site, e.g. gdrive:.../fiverr
    bytes INTEGER NOT NULL,
    placed_at TEXT NOT NULL          -- ISO 8601 UTC of the last change of location
) WITHOUT ROWID;

CREATE TABLE queue (
    url TEXT PRIMARY KEY,            -- a page to collect
    kind TEXT NOT NULL,              -- the page kind (kinds/<kind>.py)
    status TEXT NOT NULL CHECK(status IN ('pending','done','failed','gone')),
                                     -- failed: given up after every retry; gone: 404/410
    attempts INTEGER NOT NULL DEFAULT 0,
    ready_at REAL NOT NULL,          -- unix seconds (not ISO: the queue's own clock) when the
                                     -- page may be taken; a page never read again is ~2126
    error TEXT,                      -- the last error of a pending or failed page
    added_at TEXT NOT NULL,
    done_at TEXT
) WITHOUT ROWID;

CREATE TABLE walk (
    listing TEXT PRIMARY KEY,        -- the listing's address without the page number
    covered_at TEXT,                 -- everything published before it was walked; NULL: first walk
    since_at TEXT,                   -- running walk: it ends at entries published before this
    newest_at TEXT,                  -- running walk: covered_at once it is over
    next_url TEXT,                   -- running walk: the page it reads next; NULL: none runs
    joins_at TEXT,                   -- running walk: next_url must show an entry at least this new
    rereads INTEGER NOT NULL DEFAULT 0,
                                     -- running walk: times next_url did not and was read again
    total INTEGER                    -- entries of the listing by the site's count (ADR-0023)
) WITHOUT ROWID;

CREATE TABLE unmapped_field (
    entity TEXT NOT NULL,            -- the table whose page had the field, e.g. 'seller'
    field TEXT NOT NULL,             -- the field's path in the page's data, e.g. 'buyer.cssTier'
    value_type TEXT NOT NULL,        -- 'text', 'integer', 'real', 'boolean', 'list', 'object'
    example TEXT,                    -- one value as text (scalars only, up to 200 characters)
    PRIMARY KEY(entity, field)
) WITHOUT ROWID;

CREATE TABLE category (
    category_slug TEXT PRIMARY KEY,        -- e.g. 'ai-apps-integration'
    name TEXT,                             -- 'AI Apps & Integration'
    group_slug TEXT,                       -- the category group, e.g. 'web-mobile-software-dev'
    group_name TEXT                        -- 'Web, Mobile & Software Dev'
);

CREATE TABLE skill (
    skill_uid TEXT PRIMARY KEY,            -- Upwork ontology uid
    name TEXT
);

CREATE TABLE job (
    job_id TEXT PRIMARY KEY,               -- '~02...' from the job URL (ciphertext)
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES job_version(version_id)
);

CREATE TABLE job_version (
    version_id INTEGER PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES job(job_id),
    observed_at TEXT NOT NULL,             -- when this version was first read
    last_seen_at TEXT NOT NULL,            -- last read with the same content
    content_hash TEXT NOT NULL,
    availability TEXT NOT NULL CHECK(availability IN ('available','no_longer_available','private')),
    url TEXT NOT NULL,
    job_uid INTEGER,                       -- Upwork numeric job uid
    title TEXT,
    description TEXT,
    posted_at TEXT,                        -- job.postedOn / JSON-LD datePosted
    published_at TEXT,                     -- job.publishTime
    renewed INTEGER,                       -- 1 when the client renewed (bumped) the job
    contract_type TEXT CHECK(contract_type IN ('fixed','hourly')),
    budget_cents INTEGER,                  -- fixed price
    hourly_min_cents INTEGER,
    hourly_max_cents INTEGER,
    currency TEXT,                         -- 'USD'
    duration_label TEXT,                   -- '1 to 3 months'
    duration_weeks INTEGER,
    workload TEXT,                         -- 'Less than 30 hrs/week' ...
    experience_level TEXT CHECK(experience_level IN ('entry','intermediate','expert')),
    positions_to_hire INTEGER,
    contract_to_hire INTEGER,              -- 1/0
    category_slug TEXT REFERENCES category(category_slug),
    occupation TEXT,                       -- the job's specialty (sands.occupation.prefLabel)
    proposals INTEGER,                     -- clientActivity.totalApplicants
    proposals_range TEXT,                  -- the visible tier, e.g. '20 to 50'
    interviewing INTEGER,
    invites_sent INTEGER,
    unanswered_invites INTEGER,
    hired INTEGER,
    client_last_active_at TEXT,
    client_country TEXT,                   -- as Upwork writes it: 'United States' or 'USA'
    client_country_code TEXT,              -- ISO 3166 alpha-2 of client_country, e.g. 'US'
    client_city TEXT,
    client_timezone TEXT,
    client_payment_verified INTEGER,
    client_phone_verified INTEGER,
    client_spent_cents INTEGER,            -- total spent on Upwork
    client_rating REAL,                    -- 0..5
    client_reviews INTEGER,
    client_hires INTEGER,                  -- jobs with hires
    client_active_hires INTEGER,
    client_member_since TEXT,              -- company contract date
    client_company_size INTEGER,
    client_industry TEXT,
    client_is_enterprise INTEGER,
    client_is_top INTEGER,
    min_job_success_score INTEGER,         -- required JSS, 0 = none
    min_hours INTEGER,                     -- required Upwork hours, 0 = none
    min_hours_week INTEGER,                -- hours a week the job needs (minHoursWeek)
    english_level INTEGER,                 -- required English level, 0 = any
    rising_talent INTEGER,
    portfolio_required INTEGER,
    local_market INTEGER,                  -- 1: the client prefers freelancers near them
    location_check_required INTEGER,
    deadline TEXT,                         -- job.deadline when the client set one
    hiring_now INTEGER,                    -- job.hiringNow
    job_status INTEGER,                    -- job.status as the site numbers it (1 seen: open)
    client_hours REAL,                     -- hours billed by the client's freelancers
    client_assignments INTEGER,            -- contracts the client ever made
    client_utc_offset_minutes INTEGER      -- the client's time zone offset, e.g. -180
);

CREATE TABLE job_skill (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- order on the page, from 1
    skill_uid TEXT NOT NULL REFERENCES skill(skill_uid),
    relevance TEXT,                        -- 'MANDATORY' ...
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_segment (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- order on the page, from 1
    name TEXT,                             -- 'Employment'
    label TEXT,                            -- 'One-time project'
    type TEXT,                             -- 'EMPLOYMENT'
    value TEXT,                            -- 'EMPLOYMENT_PROJECT'
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_tool (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,
    name TEXT NOT NULL,                    -- a tool the job names (job.tools)
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_question (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- one line of the visible block, from 1
    question TEXT NOT NULL,                -- a screening question a proposal must answer
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_qualification (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- one line of 'Preferred qualifications', from 1
    text TEXT NOT NULL,                    -- e.g. 'Job Success Score: At least 90%'
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_allowed_country (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    country TEXT NOT NULL,                 -- applicants must be in one of these countries;
                                           -- no rows: open to every country
    PRIMARY KEY(version_id, country)
);

CREATE TABLE job_requirement (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- from 1, over all kinds
    kind TEXT NOT NULL,                    -- which preference of the client: 'country', 'region',
                                           -- 'state', 'timezone', 'language', 'location',
                                           -- 'location_note', 'location_flexibility'
    value TEXT NOT NULL,                   -- as the page's data writes it
    PRIMARY KEY(version_id, position)
);

CREATE TABLE job_deliverable (
    version_id INTEGER NOT NULL REFERENCES job_version(version_id),
    position INTEGER NOT NULL,             -- one line of job.deliverables, from 1
    text TEXT NOT NULL,                    -- a result the client expects
    PRIMARY KEY(version_id, position)
);

CREATE TABLE similar_job (
    similar_job_id TEXT PRIMARY KEY,       -- '~02...', as job.job_id
    title TEXT,
    description TEXT,
    contract_type TEXT CHECK(contract_type IN ('fixed','hourly')),
    budget_cents INTEGER,                  -- fixed price
    hourly_min_cents INTEGER,
    hourly_max_cents INTEGER,
    experience_level TEXT,
    duration_label TEXT,
    workload TEXT,                         -- 'Less than 30 hrs/week' ...
    created_at TEXT
);

CREATE TABLE job_similar (
    job_id TEXT NOT NULL REFERENCES job(job_id),
    similar_job_id TEXT NOT NULL REFERENCES similar_job(similar_job_id),
    position INTEGER NOT NULL,             -- order on the page, from 1
    PRIMARY KEY(job_id, similar_job_id)
);

CREATE TABLE job_card (
    job_id TEXT PRIMARY KEY REFERENCES job(job_id),  -- the job's first card in search results
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    search_url TEXT,                       -- the search where the job appeared first
    page INTEGER,
    position INTEGER,                      -- position on that page, from 1
    title TEXT,
    published_at TEXT,
    contract_type TEXT CHECK(contract_type IN ('fixed','hourly')),
    budget_cents INTEGER,
    hourly_min_cents INTEGER,
    hourly_max_cents INTEGER,
    duration_label TEXT,
    experience_level TEXT,
    client_payment_verified INTEGER,
    client_reviews INTEGER,
    premium INTEGER
);

CREATE TABLE job_brief (
    job_id TEXT PRIMARY KEY REFERENCES job(job_id),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    description TEXT,                      -- the whole text, not a cut one
    created_at TEXT,                       -- when the client began it; published_at is in job_card
    workload TEXT                          -- 'part_time', 'full_time', 'not_sure'; NULL: fixed price
);

CREATE TABLE job_brief_skill (
    job_id TEXT NOT NULL REFERENCES job(job_id),
    skill_uid TEXT NOT NULL REFERENCES skill(skill_uid),
    position INTEGER NOT NULL,             -- order on the card, from 1
    PRIMARY KEY(job_id, skill_uid)
);

CREATE VIEW file_location AS
SELECT
    f.url,
    f.sha256,
    COALESCE(p.location, 'local') AS location,
    CASE p.location
        WHEN 'cloud' THEN p.remote || '/' || p.path
        WHEN 'outbox' THEN 'outbox/' || p.path
        ELSE f.path
    END AS path
FROM files AS f
LEFT JOIN file_place AS p ON p.sha256 = f.sha256;

CREATE VIEW job_outcome AS
SELECT
    f.job_id, f.title, f.published_at, f.contract_type, f.budget_cents, f.category_slug,
    f.observed_at AS first_read_at, f.proposals AS first_proposals, f.hired AS first_hired,
    l.observed_at AS last_read_at, l.availability AS last_availability,
    l.proposals AS last_proposals, l.interviewing AS last_interviewing, l.hired AS last_hired
FROM job AS j
JOIN job_version AS l ON l.version_id = j.current_version_id
JOIN job_version AS f ON f.version_id = (
    SELECT version_id FROM job_version
    WHERE job_id = j.job_id AND availability = 'available'
    ORDER BY observed_at LIMIT 1
)
WHERE l.version_id <> f.version_id;

CREATE VIEW "job_current" AS SELECT t."job_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."availability", v."url", v."job_uid", v."title", v."description", v."posted_at", v."published_at", v."renewed", v."contract_type", v."budget_cents", v."hourly_min_cents", v."hourly_max_cents", v."currency", v."duration_label", v."duration_weeks", v."workload", v."experience_level", v."positions_to_hire", v."contract_to_hire", v."category_slug", v."occupation", v."proposals", v."proposals_range", v."interviewing", v."invites_sent", v."unanswered_invites", v."hired", v."client_last_active_at", v."client_country", v."client_country_code", v."client_city", v."client_timezone", v."client_payment_verified", v."client_phone_verified", v."client_spent_cents", v."client_rating", v."client_reviews", v."client_hires", v."client_active_hires", v."client_member_since", v."client_company_size", v."client_industry", v."client_is_enterprise", v."client_is_top", v."min_job_success_score", v."min_hours", v."min_hours_week", v."english_level", v."rising_talent", v."portfolio_required", v."local_market", v."location_check_required", v."deadline", v."hiring_now", v."job_status", v."client_hours", v."client_assignments", v."client_utc_offset_minutes" FROM "job" t LEFT JOIN "job_version" v ON v.version_id=t.current_version_id;

CREATE INDEX files_sha256 ON files(sha256);

CREATE UNIQUE INDEX file_place_path ON file_place(path);

CREATE INDEX queue_ready ON queue(kind, ready_at) WHERE status IN ('pending','done');

CREATE INDEX queue_new ON queue(kind, ready_at)
    WHERE status='pending' AND done_at IS NULL;

CREATE INDEX job_version_job ON job_version(job_id, observed_at);

CREATE INDEX job_version_published ON job_version(published_at);

CREATE INDEX job_version_category ON job_version(category_slug);

CREATE INDEX job_skill_skill ON job_skill(skill_uid);

CREATE INDEX job_brief_skill_skill ON job_brief_skill(skill_uid);

CREATE INDEX "job_version_observed" ON "job_version"(observed_at);

CREATE INDEX "job_last_seen" ON "job"(last_seen_at);
