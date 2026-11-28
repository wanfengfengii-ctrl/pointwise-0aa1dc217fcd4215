"""Delivery-counter integration of single-cell repair receipts.

A repair receipt only replaces the evidence for the one repaired cell.  Every
other cell is still judged from the paper's press impression and the
inspector's own observations, exactly as an ordinary delivery.  A paper that is
waiting for repair cannot leave on any earlier passed inspection.
"""
from inspection.compare import compare_surfaces
from proof.regions import Cell
from repair.permits import get_repair_for_paper, receive_repair_receipt
from workshop import conflict


def init_repair_delivery(db):
    # Repair permits and their close-out receipts live in the counter database;
    # this hook exists so callers can initialise the delivery side explicitly.
    from repair.permits import init_repair_permits

    init_repair_permits(db)


def receive_for_paper(db, paper_id, raw):
    if get_repair_for_paper(db, paper_id) is None:
        raise conflict('paper has no repair order to close out')
    return receive_repair_receipt(db, paper_id, raw)


def get_repair_receipt(db, paper_id):
    record = get_repair_for_paper(db, paper_id)
    return record.receipt if record is not None else None


def withheld_by_repair(db, paper_id):
    """A paper waiting for repair may not leave on an earlier inspection."""
    record = get_repair_for_paper(db, paper_id)
    if record is None:
        return False
    return record.receipt is None


def repaired_cell(db, paper_id):
    record = get_repair_for_paper(db, paper_id)
    if record is None or record.receipt is None:
        return None
    return record.permit.cell


def assess_with_repair(target_surface, press_face, observation_cells, repair_receipt):
    """Use the repair receipt only for its own cell; judge the rest normally."""
    cell = Cell(*repair_receipt['cell'])
    press = [(c, color) for c, color in press_face if c != cell]
    observation = [(c, color) for c, color in observation_cells if c != cell]
    target = [(c, color) for c, color in target_surface if c != cell]
    return compare_surfaces(target, press, observation)
