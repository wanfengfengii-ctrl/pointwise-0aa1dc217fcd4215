from dataclasses import dataclass

from inspection.coverage import Coverage, measure_coverage
from proof.palette import Color
from proof.regions import Cell, ordered_cells


@dataclass(frozen=True)
class ColorDifference:
    cell: Cell
    expected: Color
    actual: Color

    def to_json(self):
        return {'cell': self.cell.to_json(), 'expected': self.expected, 'actual': self.actual}


@dataclass(frozen=True)
class Comparison:
    status: str
    coverage: Coverage
    press_differences: tuple[ColorDifference, ...] = ()
    observation_differences: tuple[ColorDifference, ...] = ()

    def to_json(self):
        return {
            'status': self.status,
            'coverage': self.coverage.to_json(),
            'differences': {
                'press': [difference.to_json() for difference in self.press_differences],
                'observation': [difference.to_json() for difference in self.observation_differences],
            },
        }


def _color_differences(target, actual):
    return tuple(
        ColorDifference(cell, target[cell], actual[cell])
        for cell in ordered_cells(target) if target[cell] != actual[cell]
    )


def compare_surfaces(target_entries, press_entries, observation_entries):
    target = dict(target_entries)
    press = dict(press_entries)
    observation = dict(observation_entries)
    coverage = measure_coverage(target, press, observation)
    if coverage.missing_press or coverage.missing_observation:
        return Comparison('missing_evidence', coverage)
    press_differences = _color_differences(target, press)
    observation_differences = _color_differences(target, observation)
    status = 'passed'
    if coverage.extra_press or coverage.extra_observation or press_differences or observation_differences:
        status = 'mismatch'
    return Comparison(status, coverage, press_differences, observation_differences)
