"""Run a two-stage linearity and efficiency sweep from an AutoGrad preset."""
from __future__ import annotations

import argparse
import copy
import csv
import math
from pathlib import Path

from run_pipeline import run_pipeline
from coilgen.presets import load_config_preset
from coilgen.tradeoff import LinearityComparison, best_at_floor, draw_tradeoff


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('preset', help='AutoGrad configuration preset JSON')
    parser.add_argument('output', type=Path, help='New folder for the candidate runs and reports')
    parser.add_argument('--floor', type=float, default=.55, help='Minimum efficiency in mT/m/A')
    args = parser.parse_args()
    cfg = load_config_preset(args.preset)
    if not math.isfinite(args.floor) or args.floor < 0:
        parser.error('--floor must be finite and nonnegative')
    if not math.isfinite(cfg.tikhonov_factor) or cfg.tikhonov_factor <= 0:
        parser.error('The preset must have a positive, finite Tikhonov value')

    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    comparison = LinearityComparison(
        [1000 * cfg.target.rx, 1000 * cfg.target.ry, 1000 * cfg.target.rz],
        cfg.gradient_axis, cfg.b0_direction)
    folder = args.output.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    rows = []
    columns = ('plot_index', 'blend_percent', 'tikhonov', 'efficiency', 'rms_percent',
               'r_squared', 'peak_percent', 'surface_peak_percent', 'surface_peak_xyz_mm', 'path', 'error')
    with (folder / 'tradeoff.csv').open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()

        def run_candidate(blend, tikhonov):
            candidate = copy.deepcopy(cfg)
            candidate.target.weighting = 'blend'
            candidate.target.volume_weight_percent = blend
            candidate.tikhonov_factor = tikhonov
            candidate.control.run_gradient = candidate.control.run_leads = True
            candidate.control.run_shell = False
            candidate.fasthenry.enabled = candidate.show_plots = False
            candidate.output_dir = str(folder / f'blend_{blend}_tk_{tikhonov:.10g}')
            row = {'blend_percent': blend, 'tikhonov': tikhonov}
            try:
                result = run_pipeline(candidate)
                if result.needs_revision or result.discarded:
                    raise ValueError(result.message or 'The final conductor failed geometry checks.')
                field_path = Path(result.field_plots['data_path'])
                path = field_path.with_name(field_path.name.replace('_field_data.npz', '_current_path.npz'))
                row.update(comparison.score(path))
            except Exception as error:
                row['error'] = str(error)
                print(f'Candidate failed: {error}', flush=True)
            if 'error' not in row:
                row['plot_index'] = len(rows) + 1
                rows.append(row)
            writer.writerow(row)
            stream.flush()

        for blend in (0, 25, 50, 75, 100):
            run_candidate(blend, cfg.tikhonov_factor)
        ranked = sorted(rows, key=lambda row: (
            row['efficiency'] < args.floor,
            max(0, args.floor - row['efficiency']),
            row['rms_percent']))
        for row in ranked[:2]:
            for multiplier in (.5, .75, 1.25, 1.5):
                run_candidate(row['blend_percent'], cfg.tikhonov_factor * multiplier)

    if not rows:
        parser.exit(1, f'No final conductors could be scored. See {folder / "tradeoff.csv"}\n')
    figure = Figure(figsize=(8, 5), layout='tight')
    draw_tradeoff(figure, rows, args.floor)
    FigureCanvasAgg(figure).print_png(folder / 'tradeoff.png')
    winner = best_at_floor(rows, args.floor)
    if winner is None:
        print(f'No candidate reached {args.floor:g} mT/m/A.')
    else:
        print(f'Lowest RMS above the floor: {winner["blend_percent"]}% volume weighting, '
              f'Tikhonov {winner["tikhonov"]:g}, {winner["efficiency"]:.4f} mT/m/A, '
              f'{winner["rms_percent"]:.2f}% RMS.')
    print(f'Reports saved in {folder}')


if __name__ == '__main__':
    main()
