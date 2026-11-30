import json
import sqlite3
from pathlib import Path
from threading import RLock


class Store:
    """SQLite owns publication pointers and durable job events in one transaction."""

    def __init__(self, root: Path):
        root.mkdir(parents=True, exist_ok=True)
        self.root = root
        self.lock = RLock()
        self.db = sqlite3.connect(root / 'knowledge.sqlite3', check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS repos (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS snapshots (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (job TEXT, seq INTEGER, payload TEXT NOT NULL, PRIMARY KEY(job, seq));
            CREATE TABLE IF NOT EXISTS checkpoints (job TEXT, name TEXT, payload TEXT NOT NULL, PRIMARY KEY(job,name));
            CREATE TABLE IF NOT EXISTS embeddings (model TEXT, content TEXT, vector TEXT NOT NULL, PRIMARY KEY(model,content));
            CREATE TABLE IF NOT EXISTS retrieval (snapshot TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS answers (id TEXT PRIMARY KEY, payload TEXT NOT NULL);
        ''')
        self.db.commit()

    def get(self, table, key):
        assert table in ('repos', 'snapshots', 'jobs','answers')
        with self.lock:
            row = self.db.execute(f'SELECT payload FROM {table} WHERE id=?', (key,)).fetchone()
        return json.loads(row[0]) if row else None

    def all(self, table):
        assert table in ('repos', 'snapshots', 'jobs','answers')
        with self.lock:
            rows = self.db.execute(f'SELECT payload FROM {table} ORDER BY rowid DESC').fetchall()
        return [json.loads(row[0]) for row in rows]

    def put(self, table, value):
        assert table in ('repos', 'snapshots', 'jobs','answers')
        with self.lock, self.db:
            self.db.execute(f'INSERT OR REPLACE INTO {table} VALUES (?, ?)', (value['id'], json.dumps(value, ensure_ascii=False)))

    def event(self, job, event, data):
        with self.lock, self.db:
            seq = self.db.execute('SELECT COALESCE(MAX(seq), 0)+1 FROM events WHERE job=?', (job,)).fetchone()[0]
            payload = dict(data, job_id=job, seq=seq, event=event)
            self.db.execute('INSERT INTO events VALUES (?, ?, ?)', (job, seq, json.dumps(payload, ensure_ascii=False)))
        return payload

    def events(self, job, after=0):
        with self.lock:
            rows = self.db.execute('SELECT payload FROM events WHERE job=? AND seq>? ORDER BY seq', (job, after)).fetchall()
        return [json.loads(row[0]) for row in rows]

    def publish(self, snapshot):
        with self.lock, self.db:
            # Fixed commit + analyzer version snapshots are immutable and reusable.
            self.db.execute('INSERT OR IGNORE INTO snapshots VALUES (?, ?)', (snapshot['id'], json.dumps(snapshot, ensure_ascii=False)))
            repo = self.get('repos', snapshot['repo_id'])
            repo['active_snapshot_id'] = snapshot['id']
            self.db.execute('UPDATE repos SET payload=? WHERE id=?', (json.dumps(repo, ensure_ascii=False), repo['id']))

    def checkpoint(self, job, name, value=None):
        with self.lock, self.db:
            if value is not None:
                self.db.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?,?)',(job,name,json.dumps(value,ensure_ascii=False)))
            row=self.db.execute('SELECT payload FROM checkpoints WHERE job=? AND name=?',(job,name)).fetchone()
        return json.loads(row[0]) if row else None

    def cached_vector(self, model, content, vector=None):
        with self.lock, self.db:
            if vector is not None:
                self.db.execute('INSERT OR REPLACE INTO embeddings VALUES (?,?,?)',(model,content,json.dumps(vector)))
            row=self.db.execute('SELECT vector FROM embeddings WHERE model=? AND content=?',(model,content)).fetchone()
        return json.loads(row[0]) if row else None

    def retrieval_index(self, sid, value=None):
        with self.lock, self.db:
            if value is not None:
                self.db.execute('INSERT OR REPLACE INTO retrieval VALUES (?,?)',(sid,json.dumps(value,ensure_ascii=False)))
            row=self.db.execute('SELECT payload FROM retrieval WHERE snapshot=?',(sid,)).fetchone()
        return json.loads(row[0]) if row else None
