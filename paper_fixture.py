from dataclasses import dataclass


class FixtureConflict(ValueError):
    pass


@dataclass(frozen=True)
class Face:
    color: str | None
    cover_edge: bool


@dataclass(frozen=True)
class Reading:
    action: str
    face: Face
    corner_mark: str | None = None


class PaperTable:
    def __init__(self, *, base_color, top_color, artwork_layer, mark, cover_color):
        if artwork_layer not in {'base', 'top'} or top_color is None:
            raise ValueError('requires a visible top layer and an original artwork layer')
        self._base = base_color
        self._top = top_color
        self._artwork = artwork_layer
        self._mark = mark
        self._cover = cover_color
        self._peeled = False
        self._sealed = False
        self._tested = False

    def view(self):
        exposed = self._base if self._peeled else self._top
        color = self._cover if self._sealed and self._cover is not None else exposed
        return Face(color, self._sealed)

    def apply(self, action):
        if self._sealed:
            raise FixtureConflict('the cover seals the corner and existing layers')
        mark = None
        if action == 'probe':
            if self._tested or self._peeled:
                raise FixtureConflict('the test corner is unavailable')
            self._tested = True
            mark = self._mark
        elif action == 'peel':
            if self._peeled:
                raise FixtureConflict('no removable layer remains')
            self._peeled = True
        elif action == 'cover':
            self._sealed = True
        else:
            raise FixtureConflict('unknown paper action')
        return Reading(action, self.view(), mark)

    def artwork_intact_for_test(self):
        return self._artwork == 'base' or not self._peeled
