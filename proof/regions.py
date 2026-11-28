from dataclasses import dataclass

from workshop import array, invalid, object_fields


@dataclass(frozen=True)
class Cell:
    x: int
    y: int

    def to_json(self):
        return [self.x, self.y]


@dataclass(frozen=True)
class Region:
    cells: frozenset[Cell]

    def to_json(self):
        return [cell.to_json() for cell in ordered_cells(self.cells)]


def parse_cell(raw):
    if not isinstance(raw, list) or len(raw) != 2 or any(type(axis) is not int for axis in raw):
        raise invalid('a cell must contain two integer coordinates [x,y]')
    return Cell(*raw)


def parse_region(raw):
    cells = [parse_cell(item) for item in array(raw, 'region')]
    unique = frozenset(cells)
    if not unique or len(unique) != len(cells):
        raise invalid('region must contain distinct cells and cannot be empty')
    return Region(unique)


def ordered_cells(cells):
    return tuple(sorted(cells, key=lambda cell: (cell.y, cell.x)))


def validate_cell_in_region(cell, region):
    if cell not in region.cells:
        raise invalid(f'cell {cell.to_json()} lies outside the declared region')


def parse_cell_entries(raw, field, value_key, parse_value):
    entries = {}
    for item in array(raw, field):
        object_fields(item, 'cell', value_key)
        cell = parse_cell(item['cell'])
        if cell in entries:
            raise invalid(f'duplicate cell {cell.to_json()} in {field}')
        entries[cell] = parse_value(item[value_key])
    return tuple((cell, entries[cell]) for cell in ordered_cells(entries))


def encode_cell_entries(entries, value_key='color'):
    return [{'cell': cell.to_json(), value_key: value} for cell, value in entries]
