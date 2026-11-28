from delivery.receipt_store import save_first_delivery
from inspection.results import get_inspection
from orders.papers import get_paper
from proof.editions import get_edition
from repair.delivery_gate import assess_with_repair, get_repair_receipt, withheld_by_repair
from workshop import atomic, conflict, identifier, object_fields


def release_paper(db, raw):
    object_fields(raw, 'paper_id', 'inspection_id')
    paper_id = identifier(raw['paper_id'], 'paper_id')
    inspection_id = identifier(raw['inspection_id'], 'inspection_id')
    with atomic(db):
        if withheld_by_repair(db, paper_id):
            raise conflict('paper is still waiting for its single-cell repair')
        result = get_inspection(db, inspection_id)
        if result is None or result.paper_id != paper_id:
            raise conflict('delivery requires an accepted inspection for this paper')
        repair_receipt = get_repair_receipt(db, paper_id)
        if repair_receipt is None:
            if result.status != 'passed':
                raise conflict('delivery requires an accepted inspection for this paper')
        else:
            edition = get_edition(db, result.edition_id)
            merged = assess_with_repair(
                edition.surface, result.evidence.receipt.actual.face,
                result.observation.cells, repair_receipt,
            )
            if merged.status != 'passed':
                raise conflict('inspection plus repair receipt do not cover the whole paper')
        paper = get_paper(db, paper_id)
        return save_first_delivery(
            db, paper_id, paper.class_id, inspection_id, result.edition_id,
        )
