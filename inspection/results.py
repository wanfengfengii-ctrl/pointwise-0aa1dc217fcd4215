from dataclasses import dataclass

from inspection.compare import compare_surfaces
from inspection.evidence import ReceivedEvidence, get_received_evidence, receive_press_evidence
from inspection.observations import Observation, get_observation, normalize_observation, save_observation
from proof.editions import get_edition
from workshop import atomic, conflict, dumps, identifier, loads, object_fields


@dataclass(frozen=True)
class InspectionResult:
    inspection_id: str
    evidence: ReceivedEvidence
    observation: Observation
    assessment: dict

    @property
    def paper_id(self):
        return self.evidence.receipt.paper_id

    @property
    def edition_id(self):
        return self.evidence.receipt.edition_id

    @property
    def status(self):
        return self.assessment['status']

    def to_json(self):
        return {
            'inspection_id': self.inspection_id,
            'paper_id': self.paper_id,
            'edition_id': self.edition_id,
            'receipt': self.evidence.receipt.to_json(),
            'observations': self.observation.to_json(),
            **self.assessment,
        }


def init_results(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS inspections (
            inspection_id TEXT PRIMARY KEY REFERENCES observations(inspection_id),
            receipt_id TEXT NOT NULL REFERENCES press_evidence(receipt_id),
            assessment TEXT NOT NULL
        )
    ''')


def get_inspection(db, inspection_id):
    row = db.execute('''
        SELECT receipt_id, assessment FROM inspections WHERE inspection_id = ?
    ''', (inspection_id,)).fetchone()
    if row is None:
        return None
    receipt_id, assessment = row
    return InspectionResult(
        inspection_id, get_received_evidence(db, receipt_id), get_observation(db, inspection_id),
        loads(assessment),
    )


def inspect_paper(db, raw):
    object_fields(raw, 'inspection_id', 'paper_id', 'receipt', 'observations')
    inspection_id = identifier(raw['inspection_id'], 'inspection_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    with atomic(db):
        evidence = receive_press_evidence(db, paper_id, raw['receipt'])
        receipt = evidence.receipt
        edition = get_edition(db, receipt.edition_id)
        observation = normalize_observation(inspection_id, paper_id, raw['observations'], edition.artwork.palette)
        saved = get_inspection(db, inspection_id)
        if saved is not None:
            if saved.evidence != evidence or saved.observation != observation:
                raise conflict('inspection_id already denotes different evidence or observations')
            return saved
        assessment = compare_surfaces(edition.surface, receipt.actual.face, observation.cells).to_json()
        save_observation(db, observation)
        db.execute('INSERT INTO inspections VALUES (?, ?, ?)', (
            inspection_id, receipt.receipt_id, dumps(assessment)
        ))
        return InspectionResult(inspection_id, evidence, observation, assessment)
