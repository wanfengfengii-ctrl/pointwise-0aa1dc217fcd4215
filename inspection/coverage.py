from dataclasses import dataclass

from proof.regions import Cell, ordered_cells


@dataclass(frozen=True)
class Coverage:
    missing_press: tuple[Cell, ...]
    missing_observation: tuple[Cell, ...]
    extra_press: tuple[Cell, ...]
    extra_observation: tuple[Cell, ...]

    def to_json(self):
        return {
            'missing_press': [cell.to_json() for cell in self.missing_press],
            'missing_observation': [cell.to_json() for cell in self.missing_observation],
            'extra_press': [cell.to_json() for cell in self.extra_press],
            'extra_observation': [cell.to_json() for cell in self.extra_observation],
        }


def measure_coverage(target, press, observation):
    target_cells, press_cells, observed_cells = set(target), set(press), set(observation)
    return Coverage(
        ordered_cells(target_cells - press_cells),
        ordered_cells(target_cells - observed_cells),
        ordered_cells(press_cells - target_cells),
        ordered_cells(observed_cells - target_cells),
    )
