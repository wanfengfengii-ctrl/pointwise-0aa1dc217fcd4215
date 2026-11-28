from dataclasses import dataclass

from proof.palette import Color, validate_color
from proof.regions import Cell, encode_cell_entries, parse_cell_entries
from workshop import array


@dataclass(frozen=True)
class PressSurface:
    applications: tuple[tuple[Cell, tuple[Color, ...]], ...]

    @property
    def face(self):
        return tuple(
            (cell, next((color for color in reversed(layers) if color is not None), None))
            for cell, layers in self.applications
        )

    def cells_json(self):
        return encode_cell_entries(((cell, list(layers)) for cell, layers in self.applications), 'layers')


def normalize_press_cells(raw, palette=None):
    def parse_layers(value):
        return tuple(validate_color(color, palette) for color in array(value, 'layers'))

    return PressSurface(parse_cell_entries(raw, 'cells', 'layers', parse_layers))
