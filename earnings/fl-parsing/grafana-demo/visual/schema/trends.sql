-- The database's own schema (sqlite_master) as google-trends e40dd4f creates it. A copy: do not edit by hand.

CREATE TABLE query(term TEXT PRIMARY KEY, parent TEXT, depth INTEGER,
        state TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, added REAL, updated REAL,
        ready_at REAL DEFAULT 0, owner TEXT, lease_until REAL);

CREATE TABLE batch(id INTEGER PRIMARY KEY, term TEXT, provider TEXT,
        fetched REAL, geo TEXT, timeframe TEXT, rows INTEGER, discovery_error TEXT);

CREATE TABLE series(batch_id INTEGER, date TEXT, value REAL, partial INTEGER,
        PRIMARY KEY(batch_id, date));

CREATE TABLE setting(key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE claim(kind TEXT NOT NULL, term TEXT NOT NULL,
        owner TEXT NOT NULL, lease_until REAL NOT NULL, PRIMARY KEY(kind, term));

CREATE TABLE worker(slot INTEGER PRIMARY KEY, pid INTEGER,
        version INTEGER, started REAL, seen REAL, phase TEXT);

CREATE TABLE route_pause(key TEXT PRIMARY KEY, until REAL);

CREATE TABLE network_streak(kind TEXT, term TEXT, count INTEGER,
        PRIMARY KEY(kind, term));

CREATE TABLE edge(parent TEXT, child TEXT, discovered REAL, PRIMARY KEY(parent, child));

CREATE TABLE discovery(term TEXT PRIMARY KEY, state TEXT DEFAULT 'pending',
        ready_at REAL DEFAULT 0, attempts INTEGER DEFAULT 0);

CREATE TABLE branch_root(term TEXT PRIMARY KEY);

CREATE TABLE branch_policy(term TEXT PRIMARY KEY,
        blocked INTEGER NOT NULL CHECK(blocked IN (0,1)), updated REAL NOT NULL);

CREATE TABLE weight(term TEXT PRIMARY KEY, value REAL, low REAL, high REAL,
        anchor TEXT, measured REAL, status TEXT);

CREATE TABLE comparison(id INTEGER PRIMARY KEY, term TEXT, anchor TEXT,
        window TEXT, provider TEXT, measured REAL, payload TEXT);

CREATE TABLE weight_retry(term TEXT PRIMARY KEY, ready REAL, attempts INTEGER);

CREATE TABLE calibration(term TEXT, amount REAL, unit TEXT, geo TEXT,
        window TEXT, source TEXT, recorded REAL);

CREATE TABLE related_job(term TEXT PRIMARY KEY, state TEXT DEFAULT 'pending',
        ready REAL DEFAULT 0, attempts INTEGER DEFAULT 0);

CREATE TABLE related_response(id INTEGER PRIMARY KEY, parent TEXT, geo TEXT,
        window TEXT, fetched REAL, provider TEXT, payload TEXT);

CREATE TABLE related_edge(response_id INTEGER, parent TEXT, child TEXT, kind TEXT,
        rank INTEGER, value REAL, formatted TEXT, PRIMARY KEY(response_id, kind, child));

CREATE TABLE serp_check(
        term TEXT NOT NULL, day TEXT NOT NULL, status TEXT NOT NULL,
        checked_at REAL NOT NULL, claim_id TEXT NOT NULL,
        source_id TEXT UNIQUE, location TEXT,
        organic TEXT, ads TEXT, fiverr_rank INTEGER, error TEXT,
        PRIMARY KEY(term, day));

CREATE TABLE mark(
        term TEXT NOT NULL,
        root TEXT NOT NULL DEFAULT '',   -- '' when the fact does not depend on a root
        name TEXT NOT NULL,              -- embed, overlap, jev, jev_neighbour, serp_*, cpc, volume, ...
        value REAL,                      -- the number: cosine, probability, share, price, ...
        label TEXT,                      -- a category: yes | adjacent | no, ...
        detail TEXT,                     -- extra text: the neighbour a label was taken from, ...
        source TEXT,                     -- who measured it: model or service id
        version TEXT,                    -- question/description/method version it was measured under
        at REAL NOT NULL,                -- when it was measured (unix seconds)
        PRIMARY KEY(term, root, name));

CREATE TABLE decision(  -- the tier the collector reads, set by analyst/decide.py (#80)
    term TEXT NOT NULL,
    root TEXT NOT NULL,
    tier TEXT NOT NULL,    -- main | lower | grey
    rule TEXT NOT NULL,    -- rule name and the fact that decided, e.g. "cascade-b jev:yes"
    decided_at REAL NOT NULL,
    PRIMARY KEY(term, root));

CREATE TABLE analyst_state(key TEXT PRIMARY KEY, value TEXT, updated REAL);

CREATE TABLE root_topic(  -- what a root's research topic means, put in the judge question
    root TEXT PRIMARY KEY,
    description TEXT NOT NULL,
    updated REAL NOT NULL);

CREATE TABLE node_vector(  -- embedding of a node, unit length, float16 (issue #54)
    term TEXT PRIMARY KEY,
    model TEXT NOT NULL,   -- embedding model id; another model's vectors are encoded again
    vector BLOB NOT NULL);

CREATE VIEW query_mark AS
SELECT q.term, q.depth, e.root,
       e.value AS embed, o.value AS overlap,
       j.label AS jev, j.value AS jev_p, j.version AS jev_version,
       n.label AS neighbour, n.detail AS neighbour_of, n.value AS neighbour_cos,
       c.value AS cpc, v.value AS volume, s.value AS serp_score
FROM query q
LEFT JOIN mark e ON e.term=q.term AND e.name='embed'
LEFT JOIN mark o ON o.term=q.term AND o.root=e.root AND o.name='overlap'
LEFT JOIN mark j ON j.term=q.term AND j.root=e.root AND j.name='jev'
LEFT JOIN mark n ON n.term=q.term AND n.root=e.root AND n.name='jev_neighbour'
LEFT JOIN mark c ON c.term=q.term AND c.root='' AND c.name='cpc'
LEFT JOIN mark v ON v.term=q.term AND v.root='' AND v.name='volume'
LEFT JOIN mark s ON s.term=q.term AND s.root='' AND s.name='serp_score';

CREATE INDEX comparison_term_latest ON comparison(term, id DESC);

CREATE INDEX related_response_parent ON related_response(parent, geo, window);

CREATE INDEX edge_child ON edge(child);

CREATE INDEX batch_term ON batch(term);

CREATE INDEX mark_name ON mark(name, root);

CREATE INDEX decision_tier ON decision(tier);
