from dataclasses import dataclass

from workshop import array, invalid, text

Color = str | None


@dataclass(frozen=True)
class Palette:
    names: tuple[str, ...]

    def to_json(self):
        return list(self.names)


def validate_palette(raw):
    names = tuple(text(item, 'ink name') for item in array(raw, 'palette'))
    if len(set(names)) != len(names):
        raise invalid('palette contains duplicate ink names')
    return Palette(names)


def validate_color(value, palette=None):
    if value is None:
        return None
    name = text(value, 'ink name')
    if palette is not None and name not in palette.names:
        raise invalid(f'unknown ink color {name!r}')
    return name
