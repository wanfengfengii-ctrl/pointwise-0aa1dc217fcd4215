from dataclasses import asdict, dataclass

from workshop import atomic, conflict, identifier, missing, object_fields, text


@dataclass(frozen=True)
class ClassSession:
    class_id: str
    title: str

    def to_json(self):
        return asdict(self)


@dataclass(frozen=True)
class Paper:
    paper_id: str
    class_id: str

    def to_json(self):
        return asdict(self)


def init_papers(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS classes (
            class_id TEXT PRIMARY KEY,
            title TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS papers (
            paper_id TEXT PRIMARY KEY,
            class_id TEXT NOT NULL REFERENCES classes(class_id)
        )
    ''')


def get_class(db, class_id):
    row = db.execute('SELECT class_id, title FROM classes WHERE class_id = ?', (class_id,)).fetchone()
    return ClassSession(*row) if row else None


def get_paper(db, paper_id):
    row = db.execute('SELECT paper_id, class_id FROM papers WHERE paper_id = ?', (paper_id,)).fetchone()
    return Paper(*row) if row else None


def register_class(db, raw):
    object_fields(raw, 'class_id', 'title')
    entry = ClassSession(identifier(raw['class_id'], 'class_id'), text(raw['title'], 'title'))
    with atomic(db):
        db.execute('''
            INSERT INTO classes VALUES (?, ?) ON CONFLICT(class_id) DO NOTHING
        ''', (entry.class_id, entry.title))
        stored = get_class(db, entry.class_id)
        if stored != entry:
            raise conflict('class_id already has different details')
        return stored


def register_paper(db, raw):
    object_fields(raw, 'paper_id', 'class_id')
    entry = Paper(identifier(raw['paper_id'], 'paper_id'), identifier(raw['class_id'], 'class_id'))
    with atomic(db):
        stored = get_paper(db, entry.paper_id)
        if stored is not None:
            if stored != entry:
                raise conflict('paper_id already belongs to a different class')
            return stored
        if get_class(db, entry.class_id) is None:
            raise missing('class is unknown')
        db.execute('INSERT INTO papers VALUES (?, ?)', (entry.paper_id, entry.class_id))
        return entry
