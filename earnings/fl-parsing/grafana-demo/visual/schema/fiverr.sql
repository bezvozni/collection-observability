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
    category_id INTEGER PRIMARY KEY,       -- Fiverr categoryId
    name TEXT                              -- 'Video & Animation'
);

CREATE TABLE subcategory (
    subcategory_id INTEGER PRIMARY KEY,    -- Fiverr subCategoryId
    name TEXT,                             -- 'Video Editing'
    category_id INTEGER REFERENCES category(category_id)
);

CREATE TABLE nested_subcategory (
    nested_subcategory_id INTEGER PRIMARY KEY,  -- Fiverr nestedSubCategoryId
    name TEXT,
    subcategory_id INTEGER REFERENCES subcategory(subcategory_id)
);

CREATE TABLE skill (
    skill_id TEXT PRIMARY KEY,             -- Fiverr structured skill id
    name TEXT
);

CREATE TABLE tag (
    tag_slug TEXT PRIMARY KEY,             -- 'video-editor'
    name TEXT                              -- 'video editor'
);

CREATE TABLE industry (
    industry_id TEXT PRIMARY KEY,
    name TEXT
);

CREATE TABLE seller (
    username TEXT PRIMARY KEY,             -- fiverr.com/<username>
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES seller_version(version_id)
);

CREATE TABLE seller_version (
    version_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL REFERENCES seller(username),
    observed_at TEXT NOT NULL,             -- when this version was first read
    last_seen_at TEXT NOT NULL,            -- last read with the same content
    content_hash TEXT NOT NULL,
    seller_id INTEGER,                     -- Fiverr numeric user id
    display_name TEXT,
    one_liner TEXT,                        -- the headline under the name
    description TEXT,
    country_code TEXT,                     -- ISO 3166 alpha-2
    country TEXT,
    timezone TEXT,                         -- 'Europe/Bucharest'
    joined_at TEXT,                        -- member since
    level TEXT,                            -- 'NEW_SELLER', 'LEVEL_ONE', 'LEVEL_TWO', 'TOP_RATED' ...
    is_pro INTEGER,                        -- 1/0
    is_verified INTEGER,
    is_active INTEGER,
    is_highly_responsive INTEGER,
    is_on_vacation INTEGER,
    is_agency INTEGER,
    response_time_hours INTEGER,
    rating REAL,                           -- 0..5 over all the seller's reviews
    ratings_count INTEGER,
    hourly_rate_cents INTEGER,
    approved_gigs INTEGER,                 -- active gigs the profile declares
    completed_orders INTEGER,
    portfolio_projects INTEGER,
    profile_image_url TEXT,
    intro_video_url TEXT
);

CREATE TABLE seller_language (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    language_code TEXT NOT NULL,           -- 'EN'
    level TEXT,                            -- 'NATIVE_OR_BILINGUAL', 'FLUENT', 'CONVERSATIONAL', 'BASIC'
    PRIMARY KEY(version_id, language_code)
);

CREATE TABLE seller_skill (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    position INTEGER NOT NULL,             -- order on the profile, from 1
    skill_id TEXT NOT NULL REFERENCES skill(skill_id),
    level TEXT,                            -- 'BEGINNER', 'INTERMEDIATE', 'PRO'
    verified INTEGER,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE seller_certification (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    position INTEGER NOT NULL,
    name TEXT,
    issuer TEXT,
    year INTEGER,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE seller_education (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    position INTEGER NOT NULL,
    school TEXT,
    degree TEXT,                           -- field of study
    degree_title TEXT,                     -- 'MA', 'CERTIFICATE' ...
    country_code TEXT,
    to_year INTEGER,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE seller_work_experience (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    position INTEGER NOT NULL,
    company TEXT,
    title TEXT,
    employment_type TEXT,                  -- 'FULL_TIME' ...
    started_at TEXT,
    ended_at TEXT,
    is_current INTEGER,
    description TEXT,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE seller_gig (
    version_id INTEGER NOT NULL REFERENCES seller_version(version_id),
    position INTEGER NOT NULL,             -- the gigs the profile lists, in its order
    gig_id INTEGER NOT NULL REFERENCES gig(gig_id),
    PRIMARY KEY(version_id, position)
);

CREATE TABLE gig (
    gig_id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES gig_version(version_id)
);

CREATE TABLE gig_version (
    version_id INTEGER PRIMARY KEY,
    gig_id INTEGER NOT NULL REFERENCES gig(gig_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    seller_username TEXT REFERENCES seller(username),
    url TEXT NOT NULL,
    status TEXT,                           -- 'approved' ...
    title TEXT,
    description TEXT,                      -- text without HTML
    category_id INTEGER REFERENCES category(category_id),
    subcategory_id INTEGER REFERENCES subcategory(subcategory_id),
    nested_subcategory_id INTEGER REFERENCES nested_subcategory(nested_subcategory_id),
    rating REAL,                           -- 0..5 over the gig's reviews
    ratings_count INTEGER,
    rating_communication REAL,
    rating_quality REAL,                   -- quality of delivery
    rating_value REAL,                     -- value for money
    reviews_count INTEGER,                 -- reviews the gig page reports
    favorites INTEGER,                     -- buyers who saved the gig
    orders_in_queue INTEGER,
    is_pro INTEGER,
    currency TEXT,                         -- of the package prices: 'USD' (not the visitor's)
    min_price_cents INTEGER,               -- cheapest package
    ai_summary TEXT                        -- Fiverr's own summary of the reviews
);

CREATE TABLE gig_package (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    package_no INTEGER NOT NULL,           -- 1 basic, 2 standard, 3 premium
    title TEXT,
    description TEXT,
    price_cents INTEGER,
    delivery_hours INTEGER,
    revisions INTEGER,                     -- NULL: not stated; -1: unlimited
    extra_fast_price_cents INTEGER,
    extra_fast_hours INTEGER,
    PRIMARY KEY(version_id, package_no)
);

CREATE TABLE gig_package_feature (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    package_no INTEGER NOT NULL,
    position INTEGER NOT NULL,
    name TEXT,                             -- 'footage_length'
    label TEXT,                            -- 'Footage provided by buyer (minutes)'
    type TEXT,                             -- 'NUMERIC', 'BOOLEAN'
    included INTEGER,                      -- 1: in the package; 0: an extra for a price
    value INTEGER,
    extra_price_cents INTEGER,
    extra_hours INTEGER,
    PRIMARY KEY(version_id, package_no, position)
);

CREATE TABLE gig_tag (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    position INTEGER NOT NULL,
    tag_slug TEXT NOT NULL REFERENCES tag(tag_slug),
    PRIMARY KEY(version_id, position)
);

CREATE TABLE gig_faq (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    position INTEGER NOT NULL,
    question TEXT,
    answer TEXT,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE gig_attribute (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    name TEXT NOT NULL,                    -- 'service_type'
    value TEXT NOT NULL,                   -- 'shorts_reels'
    label TEXT,                            -- 'Shorts & reels'
    PRIMARY KEY(version_id, name, value)
);

CREATE TABLE gig_media (
    version_id INTEGER NOT NULL REFERENCES gig_version(version_id),
    position INTEGER NOT NULL,
    scope TEXT,                            -- 'gig_gallery', 'delivered_work', 'seller_intro_video'
    url TEXT NOT NULL,                     -- join files.url for the downloaded file
    PRIMARY KEY(version_id, position)
);

CREATE TABLE review (
    review_id TEXT PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES review_version(version_id)
);

CREATE TABLE review_version (
    version_id INTEGER PRIMARY KEY,
    review_id TEXT NOT NULL REFERENCES review(review_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    gig_id INTEGER REFERENCES gig(gig_id),
    reviewer TEXT,                         -- buyer username
    reviewer_country_code TEXT,
    reviewer_country TEXT,
    rating REAL,                           -- 1..5
    comment TEXT,
    comment_language TEXT,
    created_at TEXT,
    order_price_range TEXT,                -- as shown: 'Up to $50', '$100-$200'
    order_price_max_cents INTEGER,         -- upper end of that range in USD
    order_days INTEGER,                    -- how long the order took
    repeat_buyer INTEGER,
    business_buyer INTEGER,
    cancelled_order INTEGER,
    has_work_sample INTEGER,
    seller_response TEXT,
    seller_response_at TEXT
);

CREATE TABLE category_page (
    path TEXT PRIMARY KEY,                 -- '/categories/video-animation/video-editing'
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES category_page_version(version_id)
);

CREATE TABLE category_page_version (
    version_id INTEGER PRIMARY KEY,
    path TEXT NOT NULL REFERENCES category_page(path),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    gigs_total INTEGER,                    -- gigs of the category without filters
    facets_known INTEGER                   -- 0: the page had no counts by country or language
);

CREATE TABLE category_page_facet (
    version_id INTEGER NOT NULL REFERENCES category_page_version(version_id),
    facet TEXT NOT NULL,                   -- 'seller_location' or 'seller_language'
    value TEXT NOT NULL,                   -- 'UA'; a language as the site writes it ('ru', 'RU')
    gigs INTEGER NOT NULL,                 -- gigs of the category from such sellers
    PRIMARY KEY(version_id, facet, value)
);

CREATE TABLE seller_portfolio (
    username TEXT PRIMARY KEY REFERENCES seller(username),
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,            -- last read of the seller's portfolio API
    has_portfolio INTEGER,                 -- 0: the API answered 404, the seller has none
    projects INTEGER                       -- projects the portfolio reports; 0 without one
);

CREATE TABLE portfolio_project (
    project_id TEXT PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES portfolio_project_version(version_id)
);

CREATE TABLE portfolio_project_version (
    version_id INTEGER PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES portfolio_project(project_id),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    seller_username TEXT REFERENCES seller(username),
    title TEXT,
    description TEXT,
    source TEXT,                           -- 'EXTERNAL' (outside Fiverr) or a Fiverr order
    price_cents INTEGER,
    duration TEXT,                         -- 'ONE_TO_SEVEN_DAYS' ...
    started_at TEXT,
    subcategory_id INTEGER REFERENCES subcategory(subcategory_id),
    items INTEGER                          -- media items the project reports
);

CREATE TABLE portfolio_item (
    version_id INTEGER NOT NULL REFERENCES portfolio_project_version(version_id),
    position INTEGER NOT NULL,
    item_id TEXT,
    content_type TEXT,
    preview_url TEXT,
    media_url TEXT,                        -- join files.url for the downloaded file
    width INTEGER,
    height INTEGER,
    PRIMARY KEY(version_id, position)
);

CREATE TABLE portfolio_industry (
    version_id INTEGER NOT NULL REFERENCES portfolio_project_version(version_id),
    industry_id TEXT NOT NULL REFERENCES industry(industry_id),
    PRIMARY KEY(version_id, industry_id)
);

CREATE TABLE listing_page (
    page_url TEXT PRIMARY KEY,             -- listing URL (filters sorted, no tracking) + page
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    current_version_id INTEGER REFERENCES listing_page_version(version_id)
);

CREATE TABLE listing_page_version (
    version_id INTEGER PRIMARY KEY,
    page_url TEXT NOT NULL REFERENCES listing_page(page_url),
    observed_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    listing_url TEXT NOT NULL,             -- the listing without the page number
    path TEXT,                             -- '/categories/video-animation/video-editing'
    filters TEXT,                          -- the query, e.g. 'filter=rating&ref=seller_level:top_rated_seller'
    page INTEGER NOT NULL,
    page_size INTEGER,
    reported_total INTEGER,                -- the site's own result count
    has_more INTEGER
);

CREATE TABLE listing_page_gig (
    version_id INTEGER NOT NULL REFERENCES listing_page_version(version_id),
    position INTEGER NOT NULL,             -- rank on the page, from 1
    gig_id INTEGER NOT NULL REFERENCES gig(gig_id),
    seller_username TEXT REFERENCES seller(username),
    PRIMARY KEY(version_id, position)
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

CREATE VIEW "seller_current" AS SELECT t."username", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."seller_id", v."display_name", v."one_liner", v."description", v."country_code", v."country", v."timezone", v."joined_at", v."level", v."is_pro", v."is_verified", v."is_active", v."is_highly_responsive", v."is_on_vacation", v."is_agency", v."response_time_hours", v."rating", v."ratings_count", v."hourly_rate_cents", v."approved_gigs", v."completed_orders", v."portfolio_projects", v."profile_image_url", v."intro_video_url" FROM "seller" t LEFT JOIN "seller_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "gig_current" AS SELECT t."gig_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."seller_username", v."url", v."status", v."title", v."description", v."category_id", v."subcategory_id", v."nested_subcategory_id", v."rating", v."ratings_count", v."rating_communication", v."rating_quality", v."rating_value", v."reviews_count", v."favorites", v."orders_in_queue", v."is_pro", v."currency", v."min_price_cents", v."ai_summary" FROM "gig" t LEFT JOIN "gig_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "review_current" AS SELECT t."review_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."gig_id", v."reviewer", v."reviewer_country_code", v."reviewer_country", v."rating", v."comment", v."comment_language", v."created_at", v."order_price_range", v."order_price_max_cents", v."order_days", v."repeat_buyer", v."business_buyer", v."cancelled_order", v."has_work_sample", v."seller_response", v."seller_response_at" FROM "review" t LEFT JOIN "review_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "category_page_current" AS SELECT t."path", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."gigs_total", v."facets_known" FROM "category_page" t LEFT JOIN "category_page_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "portfolio_project_current" AS SELECT t."project_id", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."seller_username", v."title", v."description", v."source", v."price_cents", v."duration", v."started_at", v."subcategory_id", v."items" FROM "portfolio_project" t LEFT JOIN "portfolio_project_version" v ON v.version_id=t.current_version_id;

CREATE VIEW "listing_page_current" AS SELECT t."page_url", t.first_seen_at, t.last_seen_at, v.version_id, v.observed_at AS version_at, v."content_hash", v."listing_url", v."path", v."filters", v."page", v."page_size", v."reported_total", v."has_more" FROM "listing_page" t LEFT JOIN "listing_page_version" v ON v.version_id=t.current_version_id;

CREATE INDEX files_sha256 ON files(sha256);

CREATE UNIQUE INDEX file_place_path ON file_place(path);

CREATE INDEX queue_ready ON queue(kind, ready_at) WHERE status IN ('pending','done');

CREATE INDEX queue_new ON queue(kind, ready_at)
    WHERE status='pending' AND done_at IS NULL;

CREATE INDEX seller_version_seller ON seller_version(username, observed_at);

CREATE INDEX gig_version_gig ON gig_version(gig_id, observed_at);

CREATE INDEX gig_version_seller ON gig_version(seller_username);

CREATE INDEX gig_version_subcategory ON gig_version(subcategory_id);

CREATE INDEX gig_tag_tag ON gig_tag(tag_slug);

CREATE INDEX review_version_gig ON review_version(gig_id);

CREATE INDEX portfolio_project_version_seller
    ON portfolio_project_version(seller_username);

CREATE INDEX listing_page_gig_gig ON listing_page_gig(gig_id);

CREATE INDEX gig_media_url ON gig_media(url);

CREATE INDEX portfolio_item_media_url ON portfolio_item(media_url);

CREATE INDEX portfolio_item_preview_url ON portfolio_item(preview_url);

CREATE INDEX "seller_version_observed" ON "seller_version"(observed_at);

CREATE INDEX "seller_last_seen" ON "seller"(last_seen_at);

CREATE INDEX "gig_version_observed" ON "gig_version"(observed_at);

CREATE INDEX "gig_last_seen" ON "gig"(last_seen_at);

CREATE INDEX "review_version_observed" ON "review_version"(observed_at);

CREATE INDEX "review_last_seen" ON "review"(last_seen_at);

CREATE INDEX "review_version_key" ON "review_version"("review_id", observed_at);

CREATE INDEX "category_page_version_observed" ON "category_page_version"(observed_at);

CREATE INDEX "category_page_last_seen" ON "category_page"(last_seen_at);

CREATE INDEX "category_page_version_key" ON "category_page_version"("path", observed_at);

CREATE INDEX "portfolio_project_version_observed" ON "portfolio_project_version"(observed_at);

CREATE INDEX "portfolio_project_last_seen" ON "portfolio_project"(last_seen_at);

CREATE INDEX "portfolio_project_version_key" ON "portfolio_project_version"("project_id", observed_at);

CREATE INDEX "listing_page_version_observed" ON "listing_page_version"(observed_at);

CREATE INDEX "listing_page_last_seen" ON "listing_page"(last_seen_at);

CREATE INDEX "listing_page_version_key" ON "listing_page_version"("page_url", observed_at);
