"""Single-cell repair model.

A repair permit registers every paper condition that the counter can accept for
one cell.  The press bench alone decides which registered condition the
physical paper really is, using nothing but the readings the paper gives when
an action is applied.  This module simulates those conditions so the counter
can refuse a permit that no visible-reading route can repair, and so both the
bench and the delivery counter can check that a route really preserves the
artwork and reaches the frozen target.
"""
from dataclasses import dataclass, replace
from functools import lru_cache

from proof.palette import validate_color, validate_palette
from proof.regions import Cell, parse_cell
from workshop import array, invalid, object_fields, text

ACTION_ORDER = ('probe', 'peel', 'cover')
ARTWORK_LAYERS = ('base', 'top')
STATE_FIELDS = ('base_color', 'top_color', 'artwork_layer', 'mark', 'cover_color')
PERMIT_FIELDS = (
    'repair_id', 'paper_id', 'order_id', 'edition_id', 'cell', 'target_color',
    'allow_cover_edge', 'palette', 'states',
)
RECEIPT_FIELDS = ('receipt_id', 'repair_id', 'paper_id', 'order_id', 'edition_id', 'cell', 'steps')
STEP_FIELDS = ('operation_id', 'action', 'face', 'corner_mark')
FACE_FIELDS = ('color', 'cover_edge')


@dataclass(frozen=True)
class RepairState:
    base_color: str | None
    top_color: str
    artwork_layer: str
    mark: str
    cover_color: str | None

    def to_json(self):
        return {
            'base_color': self.base_color,
            'top_color': self.top_color,
            'artwork_layer': self.artwork_layer,
            'mark': self.mark,
            'cover_color': self.cover_color,
        }


def state_key(state):
    return (
        state.base_color is not None, state.base_color or '',
        state.top_color, state.artwork_layer, state.mark,
        state.cover_color is not None, state.cover_color or '',
    )


def canonical_states(states):
    unique = {}
    for state in states:
        unique[state_key(state)] = state
    return tuple(unique[key] for key in sorted(unique))


@dataclass(frozen=True)
class Sim:
    state: RepairState
    peeled: bool = False
    sealed: bool = False
    tested: bool = False

    @property
    def face(self):
        exposed = self.state.base_color if self.peeled else self.state.top_color
        shown = self.state.cover_color if self.sealed and self.state.cover_color is not None else exposed
        return shown, self.sealed

    @property
    def artwork_intact(self):
        return self.state.artwork_layer == 'base' or not self.peeled

    def can(self, action):
        if self.sealed:
            return False
        if action == 'probe':
            return not self.tested and not self.peeled
        if action == 'peel':
            return not self.peeled and self.state.artwork_layer == 'base'
        return action == 'cover'

    def apply(self, action):
        if action == 'probe':
            return replace(self, tested=True)
        if action == 'peel':
            return replace(self, peeled=True)
        if action == 'cover':
            return replace(self, sealed=True)
        raise ValueError('unknown paper action')

    def reading(self, action):
        after = self.apply(action)
        color, edge = after.face
        mark = self.state.mark if action == 'probe' else None
        return (action, color, edge, mark)

    def complete(self, target_color, allow_cover_edge):
        color, edge = self.face
        if not self.artwork_intact or color != target_color:
            return False
        return allow_cover_edge or not edge

    def to_payload(self):
        return {'state': self.state.to_json(), 'peeled': self.peeled,
                'sealed': self.sealed, 'tested': self.tested}


def _groups(belief, action):
    groups = {}
    for sim in belief:
        if not sim.can(action):
            return None
        reading = sim.reading(action)
        groups.setdefault(reading, set()).add(sim.apply(action))
    return groups


@lru_cache(maxsize=None)
def solvable(belief, target_color, allow_cover_edge):
    if all(sim.complete(target_color, allow_cover_edge) for sim in belief):
        return True
    for action in ACTION_ORDER:
        groups = _groups(belief, action)
        if groups is None:
            continue
        if all(
            solvable(frozenset(group), target_color, allow_cover_edge)
            for group in groups.values()
        ):
            return True
    return False


def next_actions(belief, target_color, allow_cover_edge):
    if all(sim.complete(target_color, allow_cover_edge) for sim in belief):
        return []
    allowed = []
    for action in ACTION_ORDER:
        groups = _groups(belief, action)
        if groups is None:
            continue
        if all(
            solvable(frozenset(group), target_color, allow_cover_edge)
            for group in groups.values()
        ):
            allowed.append(action)
    return allowed


def belief_for_states(states):
    return frozenset(Sim(state) for state in states)


def filter_belief(belief, action, face_color, cover_edge, corner_mark):
    groups = _groups(belief, action)
    if groups is None:
        return None
    return groups.get((action, face_color, cover_edge, corner_mark))


def parse_state(raw, palette):
    object_fields(raw, *STATE_FIELDS)
    base = validate_color(raw['base_color'], palette)
    top = validate_color(raw['top_color'], palette)
    if top is None:
        raise invalid('a paper condition must show a coloured top layer')
    cover = validate_color(raw['cover_color'], palette)
    layer = raw['artwork_layer']
    if layer not in ARTWORK_LAYERS:
        raise invalid('artwork_layer must be base or top')
    return RepairState(base, top, layer, text(raw['mark'], 'mark'), cover)


def parse_states(raw, palette):
    states = [parse_state(item, palette) for item in array(raw, 'states')]
    if not states:
        raise invalid('states must contain at least one paper condition')
    return canonical_states(states)


def validate_shared_face(states, target_color):
    faces = {state.top_color for state in states}
    if len(faces) != 1:
        raise invalid('registered paper conditions must share one initial face colour')
    if next(iter(faces)) == target_color:
        raise invalid('the initial face colour must differ from the repair target')


@dataclass(frozen=True)
class Permit:
    repair_id: str
    paper_id: str
    order_id: str
    edition_id: str
    cell: Cell
    target_color: str | None
    allow_cover_edge: bool
    palette: tuple[str, ...]
    states: tuple[RepairState, ...]

    def to_json(self):
        return {
            'repair_id': self.repair_id,
            'paper_id': self.paper_id,
            'order_id': self.order_id,
            'edition_id': self.edition_id,
            'cell': self.cell.to_json(),
            'target_color': self.target_color,
            'allow_cover_edge': self.allow_cover_edge,
            'palette': list(self.palette),
            'states': [state.to_json() for state in self.states],
        }

    @property
    def belief(self):
        return belief_for_states(self.states)

    @property
    def first_actions(self):
        return next_actions(self.belief, self.target_color, self.allow_cover_edge)


def decode_permit(raw):
    object_fields(raw, *PERMIT_FIELDS)
    from workshop import identifier

    ids = [identifier(raw[field], field) for field in
           ('repair_id', 'paper_id', 'order_id', 'edition_id')]
    cell = parse_cell(raw['cell'])
    palette = validate_palette(raw['palette'])
    target = validate_color(raw['target_color'], palette)
    if type(raw['allow_cover_edge']) is not bool:
        raise invalid('allow_cover_edge must be a boolean')
    states = parse_states(raw['states'], palette)
    validate_shared_face(states, target)
    return Permit(*ids, cell, target, raw['allow_cover_edge'], palette.names, states)


def state_reading(sim, action):
    return sim.reading(action)


def step_reading(step):
    if not isinstance(step, dict) or set(step) != set(STEP_FIELDS):
        raise invalid('expected step fields: ' + ', '.join(STEP_FIELDS))
    face = step['face']
    object_fields(face, *FACE_FIELDS)
    if type(face['cover_edge']) is not bool:
        raise invalid('face.cover_edge must be a boolean')
    return step['action'], face['color'], face['cover_edge'], step['corner_mark']
