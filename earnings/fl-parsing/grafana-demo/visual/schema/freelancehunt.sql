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

CREATE TABLE skill (
    skill_id INTEGER PRIMARY KEY,          -- Freelancehunt skill id (the API's skills[].id)
    name TEXT                              -- 'Веб-программирование'
);

CREATE TABLE tag (
    tag_id INTEGER PRIMARY KEY,            -- the API's tags[].id
    name TEXT
);

CREATE TABLE project_status (
    status_id INTEGER PRIMARY KEY,         -- 11 accepting bids, 13 terms, 12 reserve, 14 work, 21 done ...
    name TEXT                              -- 'Прием ставок'
);

CREATE TABLE employer (
    login TEXT PRIMARY KEY,                -- from /employer/<login>.html
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES employer_version(version_id)
);

CREATE TABLE employer_version (
    version_id INTEGER PRIMARY KEY,
    login TEXT NOT NULL REFERENCES employer(login),
    observed_at TEXT NOT NULL,             -- when this version was first read
    last_seen_at TEXT NOT NULL,            -- last read with the same content
    content_hash TEXT NOT NULL,
    profile_id INTEGER,                    -- numeric profile id (reviews endpoint)
    name TEXT,
    location TEXT,                         -- 'Киев, Украина'
    company TEXT,                          -- the company the employer links
    company_url TEXT,
    is_verified INTEGER,                   -- 1 when the site shows its verified badge
    has_plus INTEGER,                      -- 1 with an active Plus subscription
    projects INTEGER,                      -- the 'Projects' cell of the profile card
    average_grade REAL,                    -- 'Grade' cell, 1..5; NULL when the site shows '-'
    rating INTEGER,                        -- 'Rating' cell: Freelancehunt rating points
    projects_completed INTEGER,            -- 'Projects completed'
    freelancers_hired INTEGER,             -- 'Cooperation with freelancers'
    member_for TEXT,                       -- 'On the service': '7 лет'
    safe_projects INTEGER,                 -- 'Total projects' (paid through the Safe)
    arbitrations INTEGER,
    grade_payment REAL,                    -- average grades given by freelancers, 1..5
    grade_task REAL,                       -- task statement
    grade_requirements REAL,               -- clarity of requirements
    grade_contact REAL,
    reviews_count INTEGER,                 -- the Reviews tab counter
    freelancer_login TEXT REFERENCES freelancer(login)  -- the same person's freelancer profile
);

CREATE TABLE employer_feed (
    login TEXT PRIMARY KEY REFERENCES employer(login),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES employer_feed_version(version_id)
);

CREATE TABLE employer_feed_version (
    version_id INTEGER PRIMARY KEY,
    login TEXT NOT NULL REFERENCES employer_feed(login),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    profile_id INTEGER,                    -- the API's employer id
    rating INTEGER,                        -- Freelancehunt rating points
    average_grade REAL,                    -- out of 10, unlike employer_version (1..5)
    positive_reviews INTEGER,
    negative_reviews INTEGER,
    projects_completed INTEGER             -- the API's completed_projects
);

CREATE TABLE freelancer (
    login TEXT PRIMARY KEY,                -- from /freelancer/<login>.html
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES freelancer_version(version_id)
);

CREATE TABLE freelancer_version (
    version_id INTEGER PRIMARY KEY,
    login TEXT NOT NULL REFERENCES freelancer(login),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    profile_id INTEGER,
    name TEXT,
    location TEXT,
    availability TEXT,                     -- the status badge: 'Свободен для работы', 'Немного занят'
    is_verified INTEGER,
    has_plus INTEGER,
    positive_reviews INTEGER,              -- thumbs up on the profile card
    negative_reviews INTEGER,
    projects INTEGER,                      -- 'Projects' cell
    average_grade REAL,                    -- 'Grade' cell, 1..5
    rating INTEGER,                        -- 'Rating' cell
    bids_two_weeks INTEGER,                -- 'Bids in the last two weeks'
    clients INTEGER,                       -- 'Cooperation with clients'
    responsiveness TEXT,                   -- 'Отвечает в течение 8 часов', 'Отвечает на 75% сообщений'
    headline TEXT,                         -- the quoted line above the resume
    resume TEXT,
    safe_projects INTEGER,                 -- 'Total projects'
    success_rate INTEGER,                  -- 'Successful projects', percent
    arbitrations INTEGER,
    grade_professionalism REAL,            -- average grades given by clients, 1..5
    grade_quality REAL,
    grade_price REAL,
    grade_contact REAL,
    grade_schedule REAL,
    portfolio_count INTEGER,               -- the Portfolio tab counter
    reviews_count INTEGER,                 -- the Reviews tab counter
    employer_login TEXT REFERENCES employer(login)  -- the same person's employer profile
);

CREATE TABLE freelancer_skill (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,             -- order on the page, from 0
    skill_group TEXT,                      -- 'Программирование'
    skill_slug TEXT,                       -- 'veb-programmirovanie' from the skill link
    name TEXT NOT NULL,
    price_cents INTEGER,                   -- the freelancer's price for it
    currency TEXT,
    price_unit TEXT,                       -- 'hour' or 'project'
    PRIMARY KEY (version_id, position)
);

CREATE TABLE freelancer_specialization (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,
    skill_slug TEXT,
    name TEXT NOT NULL,
    rank INTEGER,                          -- place among freelancers of the skill: '513 место'
    rank_of INTEGER,                       -- '/3332'
    price_cents INTEGER,                   -- 'от 500 UAH за час'
    currency TEXT,
    price_unit TEXT,
    PRIMARY KEY (version_id, position)
);

CREATE TABLE freelancer_tag (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,
    tag TEXT NOT NULL,
    PRIMARY KEY (version_id, position)
);

CREATE TABLE freelancer_language (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,
    language TEXT NOT NULL,                -- 'English'
    level TEXT,                            -- 'Выше среднего', 'Носитель'
    PRIMARY KEY (version_id, position)
);

CREATE TABLE freelancer_compliment (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,
    compliment TEXT NOT NULL,              -- 'Настоящий эксперт'
    count INTEGER NOT NULL,                -- how many clients gave it (shown ones only)
    PRIMARY KEY (version_id, position)
);

CREATE TABLE freelancer_work (
    version_id INTEGER NOT NULL REFERENCES freelancer_version(version_id),
    position INTEGER NOT NULL,             -- order in the portfolio
    work_id INTEGER NOT NULL REFERENCES work(work_id),
    PRIMARY KEY (version_id, position)
);

CREATE TABLE project (
    project_id INTEGER PRIMARY KEY,        -- from /project/<slug>/<id>.html
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES project_version(version_id)
);

CREATE TABLE project_version (
    version_id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project(project_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    url TEXT NOT NULL,                     -- the project page
    title TEXT NOT NULL,
    description TEXT,                      -- plain text
    status_id INTEGER REFERENCES project_status(status_id),
    budget_cents INTEGER,                  -- NULL: no budget given (negotiable)
    currency TEXT,                         -- 'UAH', 'EUR', 'PLN', 'USD'
    safe_type TEXT,                        -- payment: 'employer', 'split', 'developer', 'person' (direct)
    is_premium INTEGER,
    is_remote_job INTEGER,                 -- 1: a remote job offer rather than a project
    is_personal INTEGER,                   -- 1: offered to one freelancer
    location TEXT,                         -- for on-site work
    employer_login TEXT REFERENCES employer(login),
    freelancer_login TEXT REFERENCES freelancer(login),  -- the chosen freelancer
    published_at TEXT,
    expires_at TEXT,                       -- when accepting bids ends
    updates_count INTEGER                  -- clarifications the employer added (project_update)
);

CREATE TABLE project_skill (
    version_id INTEGER NOT NULL REFERENCES project_version(version_id),
    position INTEGER NOT NULL,
    skill_id INTEGER NOT NULL REFERENCES skill(skill_id),
    PRIMARY KEY (version_id, position)
);

CREATE TABLE project_tag (
    version_id INTEGER NOT NULL REFERENCES project_version(version_id),
    position INTEGER NOT NULL,
    tag_id INTEGER NOT NULL REFERENCES tag(tag_id),
    PRIMARY KEY (version_id, position)
);

CREATE TABLE project_update (
    version_id INTEGER NOT NULL REFERENCES project_version(version_id),
    position INTEGER NOT NULL,
    published_at TEXT,
    description TEXT NOT NULL,
    PRIMARY KEY (version_id, position)
);

CREATE TABLE project_feed (
    project_id INTEGER PRIMARY KEY REFERENCES project(project_id),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES project_feed_version(version_id)
);

CREATE TABLE project_feed_version (
    version_id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project_feed(project_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    bids_count INTEGER                     -- the API's bid_count
);

CREATE TABLE project_page (
    project_id INTEGER PRIMARY KEY REFERENCES project(project_id),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES project_page_version(version_id)
);

CREATE TABLE project_page_version (
    version_id INTEGER PRIMARY KEY,
    project_id INTEGER NOT NULL REFERENCES project_page(project_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    title TEXT,
    budget_cents INTEGER,                  -- the page's budget line
    currency TEXT,
    category TEXT,                         -- the category links above the title, joined by ' / '
    status_id INTEGER REFERENCES project_status(status_id),  -- the step the progress widget marks
    views INTEGER,
    bids_count INTEGER,                    -- the Bids tab counter (hidden bids included)
    bids_shown INTEGER,                    -- bids the page shows (rows of bid)
    bids_hidden_notice INTEGER,            -- 1: the page says some bids are hidden
    employer_login TEXT REFERENCES employer(login)
);

CREATE TABLE project_attachment (
    version_id INTEGER NOT NULL REFERENCES project_page_version(version_id),
    position INTEGER NOT NULL,
    url TEXT NOT NULL,                     -- content.freelancehunt.com; the file is in files
    name TEXT,
    PRIMARY KEY (version_id, position)
);

CREATE TABLE bid (
    bid_id INTEGER PRIMARY KEY,            -- the page's #bid-<id>
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES bid_version(version_id)
);

CREATE TABLE bid_version (
    version_id INTEGER PRIMARY KEY,
    bid_id INTEGER NOT NULL REFERENCES bid(bid_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    project_id INTEGER NOT NULL REFERENCES project(project_id),
    freelancer_login TEXT REFERENCES freelancer(login),
    amount_cents INTEGER,                  -- the offered price
    currency TEXT,
    days INTEGER,                          -- the offered term
    published_at TEXT,
    comment TEXT                           -- the bid's text
);

CREATE TABLE bid_work (
    version_id INTEGER NOT NULL REFERENCES bid_version(version_id),
    position INTEGER NOT NULL,
    work_id INTEGER NOT NULL REFERENCES work(work_id),  -- portfolio works attached to the bid
    PRIMARY KEY (version_id, position)
);

CREATE TABLE review (
    review_id INTEGER PRIMARY KEY,         -- the endpoint's reviewId
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES review_version(version_id)
);

CREATE TABLE review_version (
    version_id INTEGER PRIMARY KEY,
    review_id INTEGER NOT NULL REFERENCES review(review_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    about TEXT NOT NULL CHECK(about IN ('employer','freelancer')),  -- whose profile it is on
    counter_review_id INTEGER,             -- the other side's review of the same project
    project_id INTEGER REFERENCES project(project_id),
    project_title TEXT,
    project_status TEXT,                   -- 'проект завершен'
    safe_type TEXT,
    budget_cents INTEGER,
    currency TEXT,
    is_contest INTEGER,
    is_personal_project INTEGER,
    is_pending INTEGER,
    employer_login TEXT REFERENCES employer(login),
    freelancer_login TEXT REFERENCES freelancer(login),
    grade INTEGER,                         -- 1..5 (10-point grades of old reviews are as given)
    comment TEXT,
    comment_language TEXT,                 -- 'uk', 'ru'
    created_at TEXT
);

CREATE TABLE work (
    work_id INTEGER PRIMARY KEY,           -- from /showcase/work/<slug>/<id>.html
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES work_version(version_id)
);

CREATE TABLE work_version (
    version_id INTEGER PRIMARY KEY,
    work_id INTEGER NOT NULL REFERENCES work(work_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    url TEXT NOT NULL,
    freelancer_login TEXT REFERENCES freelancer(login),
    title TEXT,
    description TEXT,
    category TEXT,                         -- the portfolio skill: 'Аудио и видео монтаж'
    published_on TEXT,                     -- YYYY-MM-DD
    uploaded_at TEXT,                      -- the media's upload time, when given
    views INTEGER
);

CREATE TABLE work_media (
    version_id INTEGER NOT NULL REFERENCES work_version(version_id),
    position INTEGER NOT NULL,
    media_type TEXT NOT NULL,              -- 'image', 'video', 'audio', 'file', 'youtube'
    url TEXT NOT NULL,                     -- the file (see files) or the YouTube page
    PRIMARY KEY (version_id, position)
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

CREATE VIEW "employer_current" AS SELECT t."login", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."profile_id", v."name", v."location", v."company", v."company_url", v."is_verified", v."has_plus", v."projects", v."average_grade", v."rating", v."projects_completed", v."freelancers_hired", v."member_for", v."safe_projects", v."arbitrations", v."grade_payment", v."grade_task", v."grade_requirements", v."grade_contact", v."reviews_count", v."freelancer_login" FROM "employer" t LEFT JOIN "employer_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "employer_feed_current" AS SELECT t."login", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."profile_id", v."rating", v."average_grade", v."positive_reviews", v."negative_reviews", v."projects_completed" FROM "employer_feed" t LEFT JOIN "employer_feed_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "freelancer_current" AS SELECT t."login", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."profile_id", v."name", v."location", v."availability", v."is_verified", v."has_plus", v."positive_reviews", v."negative_reviews", v."projects", v."average_grade", v."rating", v."bids_two_weeks", v."clients", v."responsiveness", v."headline", v."resume", v."safe_projects", v."success_rate", v."arbitrations", v."grade_professionalism", v."grade_quality", v."grade_price", v."grade_contact", v."grade_schedule", v."portfolio_count", v."reviews_count", v."employer_login" FROM "freelancer" t LEFT JOIN "freelancer_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "project_current" AS SELECT t."project_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."url", v."title", v."description", v."status_id", v."budget_cents", v."currency", v."safe_type", v."is_premium", v."is_remote_job", v."is_personal", v."location", v."employer_login", v."freelancer_login", v."published_at", v."expires_at", v."updates_count" FROM "project" t LEFT JOIN "project_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "project_feed_current" AS SELECT t."project_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."bids_count" FROM "project_feed" t LEFT JOIN "project_feed_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "project_page_current" AS SELECT t."project_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."title", v."budget_cents", v."currency", v."category", v."status_id", v."views", v."bids_count", v."bids_shown", v."bids_hidden_notice", v."employer_login" FROM "project_page" t LEFT JOIN "project_page_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "bid_current" AS SELECT t."bid_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."project_id", v."freelancer_login", v."amount_cents", v."currency", v."days", v."published_at", v."comment" FROM "bid" t LEFT JOIN "bid_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "review_current" AS SELECT t."review_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."about", v."counter_review_id", v."project_id", v."project_title", v."project_status", v."safe_type", v."budget_cents", v."currency", v."is_contest", v."is_personal_project", v."is_pending", v."employer_login", v."freelancer_login", v."grade", v."comment", v."comment_language", v."created_at" FROM "review" t LEFT JOIN "review_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "work_current" AS SELECT t."work_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."url", v."freelancer_login", v."title", v."description", v."category", v."published_on", v."uploaded_at", v."views" FROM "work" t LEFT JOIN "work_version" v ON v.version_id=t.current_version_id;

CREATE INDEX files_sha256 ON files(sha256);

CREATE UNIQUE INDEX file_place_path ON file_place(path);

CREATE INDEX queue_ready ON queue(kind, ready_at) WHERE status IN ('pending','done');

CREATE INDEX queue_new ON queue(kind, ready_at)
    WHERE status='pending' AND done_at IS NULL;

CREATE INDEX project_version_project ON project_version(project_id, observed_at);

CREATE INDEX project_version_published ON project_version(published_at);

CREATE INDEX project_version_employer ON project_version(employer_login);

CREATE INDEX project_skill_skill ON project_skill(skill_id);

CREATE INDEX project_page_version_project ON project_page_version(project_id);

CREATE INDEX bid_version_project ON bid_version(project_id);

CREATE INDEX bid_version_freelancer ON bid_version(freelancer_login);

CREATE INDEX review_version_employer ON review_version(employer_login);

CREATE INDEX review_version_freelancer ON review_version(freelancer_login);

CREATE INDEX work_version_freelancer ON work_version(freelancer_login);

CREATE INDEX work_media_url ON work_media(url);

CREATE INDEX project_attachment_url ON project_attachment(url);

CREATE INDEX "employer_version_observed" ON "employer_version"(observed_at);

CREATE INDEX "employer_last_seen" ON "employer"(last_seen_at);

CREATE INDEX "employer_version_key" ON "employer_version"("login", observed_at);

CREATE INDEX "employer_feed_version_observed" ON "employer_feed_version"(observed_at);

CREATE INDEX "employer_feed_last_seen" ON "employer_feed"(last_seen_at);

CREATE INDEX "employer_feed_version_key" ON "employer_feed_version"("login", observed_at);

CREATE INDEX "freelancer_version_observed" ON "freelancer_version"(observed_at);

CREATE INDEX "freelancer_last_seen" ON "freelancer"(last_seen_at);

CREATE INDEX "freelancer_version_key" ON "freelancer_version"("login", observed_at);

CREATE INDEX "project_version_observed" ON "project_version"(observed_at);

CREATE INDEX "project_last_seen" ON "project"(last_seen_at);

CREATE INDEX "project_feed_version_observed" ON "project_feed_version"(observed_at);

CREATE INDEX "project_feed_last_seen" ON "project_feed"(last_seen_at);

CREATE INDEX "project_feed_version_key" ON "project_feed_version"("project_id", observed_at);

CREATE INDEX "project_page_version_observed" ON "project_page_version"(observed_at);

CREATE INDEX "project_page_last_seen" ON "project_page"(last_seen_at);

CREATE INDEX "project_page_version_key" ON "project_page_version"("project_id", observed_at);

CREATE INDEX "bid_version_observed" ON "bid_version"(observed_at);

CREATE INDEX "bid_last_seen" ON "bid"(last_seen_at);

CREATE INDEX "bid_version_key" ON "bid_version"("bid_id", observed_at);

CREATE INDEX "review_version_observed" ON "review_version"(observed_at);

CREATE INDEX "review_last_seen" ON "review"(last_seen_at);

CREATE INDEX "review_version_key" ON "review_version"("review_id", observed_at);

CREATE INDEX "work_version_observed" ON "work_version"(observed_at);

CREATE INDEX "work_last_seen" ON "work"(last_seen_at);

CREATE INDEX "work_version_key" ON "work_version"("work_id", observed_at);
