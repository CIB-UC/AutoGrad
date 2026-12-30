"""Score finished conductors on a shared imaging volume."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from .final_field import field_at_points
from .geometry import b0_unit_vector


class LinearityComparison:
    def __init__(self, radii_mm, gradient_axis, b0_direction):
        self.radii_m = np.asarray(radii_mm, dtype=float) / 1000
        if (self.radii_m.shape != (3,) or not np.all(np.isfinite(self.radii_m))
                or np.any(self.radii_m <= 0)):
            raise ValueError('Enter three positive, finite ROI radii.')
        self.gradient_axis = gradient_axis
        self.b0_direction = b0_direction
        # Uniform Cartesian cell centers sample the interior. Include a
        # separate surface grid so peak error captures axial end rolloff.
        samples = (np.arange(16) + .5) / 8 - 1
        cube = np.array(np.meshgrid(samples, samples, samples)).reshape(3, -1)
        interior = cube[:, np.sum(cube ** 2, axis=0) <= 1]
        polar, azimuth = np.meshgrid(np.linspace(0, np.pi, 17),
                                    np.arange(32) * np.pi / 16)
        surface = np.array([np.sin(polar) * np.cos(azimuth),
                            np.sin(polar) * np.sin(azimuth), np.cos(polar)]).reshape(3, -1)
        self.coords = self.radii_m[:, None] * np.hstack((interior, surface))
        self.interior_count = interior.shape[1]
        axis = 'xyz'.index(gradient_axis)
        self.radius = self.radii_m[axis]
        self.design = np.column_stack((np.ones(self.coords.shape[1]), self.coords[axis]))

    def score(self, path_file):
        path_file = Path(path_file)
        with np.load(path_file, allow_pickle=False) as data:
            if (data['units'].item() != 'm' or data['coordinate_frame'].item() != 'physical_xyz'
                    or data['orientation'].item() != 'original_coil_current'
                    or bool(data['supply_return_included'].item())):
                raise ValueError(f'{path_file.name} uses an incompatible current-path format.')
            if (data['gradient_axis'].item(), data['b0_direction'].item()) != (
                    self.gradient_axis, self.b0_direction):
                raise ValueError('All candidates must use the same gradient axis and B₀ direction.')
            path = data['path']
        field = b0_unit_vector(self.b0_direction) @ field_at_points(path, self.coords) * 1000
        core = slice(self.interior_count)
        coefficients = np.linalg.lstsq(self.design[core], field[core], rcond=None)[0]
        residual = field - self.design @ coefficients
        efficiency = abs(float(coefficients[1]))
        scale = efficiency * self.radius
        surface_peak_index = self.interior_count + np.argmax(np.abs(residual[self.interior_count:]))
        if scale <= np.finfo(float).eps * max(1.0, np.max(np.abs(field))):
            raise ValueError(f'{path_file.name} has no measurable gradient on the shared grid.')
        return {
            'path': str(path_file.resolve()),
            'efficiency': efficiency,
            'rms_percent': float(np.sqrt(np.mean(residual[core] ** 2)) / scale * 100),
            'r_squared': float(1 - np.sum(residual[core] ** 2)
                               / np.sum((field[core] - field[core].mean()) ** 2)),
            'peak_percent': float(np.max(np.abs(residual)) / scale * 100),
            'surface_peak_percent': float(abs(residual[surface_peak_index]) / scale * 100),
            'surface_peak_xyz_mm': tuple(self.coords[:, surface_peak_index] * 1000),
        }


def best_at_floor(rows, floor):
    eligible = [row for row in rows if row['efficiency'] >= floor]
    return min(eligible, key=lambda row: (row['rms_percent'], row['peak_percent'],
                                         -row['efficiency']), default=None)


def draw_tradeoff(figure, rows, floor):
    axes = figure.add_subplot()
    winner = best_at_floor(rows, floor)
    for index, row in enumerate(rows, 1):
        x, y = row['efficiency'], row['rms_percent']
        axes.scatter(x, y, color='#147b64' if row is winner else '#386aa3')
        axes.annotate(str(index), (x, y), xytext=(5, 5), textcoords='offset points')
    axes.axvline(floor, color='#9a4927', linestyle='--', label=f'Efficiency floor ({floor:g})')
    axes.set_xlabel('Fitted gradient efficiency [mT/m/A]')
    axes.set_ylabel('Normalized volume RMS error [%]')
    axes.grid(alpha=.25)
    axes.legend()
    return winner
