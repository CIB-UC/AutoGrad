"""Compare saved final-conductor paths from AutoGrad runs."""
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk, Toplevel

import numpy as np

from coilgen.tradeoff import LinearityComparison, draw_tradeoff


def open_tradeoff_viewer(parent, initial_dir=None):
    paths = []
    while True:
        selected = filedialog.askopenfilenames(
            parent=parent, initialdir=initial_dir,
            title='Add final current paths (Cancel to finish selecting)',
            filetypes=[('Final current paths', '*_current_path.npz')])
        if not selected:
            break
        paths.extend(path for path in selected if path not in paths)
        initial_dir = str(Path(selected[-1]).parent.parent.parent)
        if not messagebox.askyesno('Compare linearity and efficiency',
                                   'Add paths from another run folder?', parent=parent):
            break
    if not paths:
        return
    roi = simpledialog.askstring('Shared imaging volume',
                                 'Enter X, Y, Z radii in mm, separated by commas.',
                                 initialvalue='125, 125, 125', parent=parent)
    if roi is None:
        return
    floor = simpledialog.askfloat('Efficiency floor', 'Minimum fitted gradient [mT/m/A]',
                                  initialvalue=.55, minvalue=0, parent=parent)
    if floor is None:
        return
    try:
        with np.load(paths[0], allow_pickle=False) as data:
            comparison = LinearityComparison([float(value) for value in roi.split(',')],
                                             data['gradient_axis'].item(),
                                             data['b0_direction'].item())
        rows = [comparison.score(path) for path in paths]
    except (OSError, KeyError, ValueError) as error:
        messagebox.showerror('Could not compare conductors', str(error), parent=parent)
        return

    from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg
    from matplotlib.figure import Figure

    window = Toplevel(parent)
    window.title('Linearity and efficiency')
    figure = Figure(figsize=(7, 4), layout='tight')
    winner = draw_tradeoff(figure, rows, floor)
    canvas = FigureCanvasTkAgg(figure, master=window)
    canvas.draw()
    canvas.get_tk_widget().pack(fill='both', expand=True)
    columns = ('candidate', 'efficiency', 'rms', 'r_squared', 'peak', 'surface_peak', 'surface_xyz')
    table = ttk.Treeview(window, columns=columns, show='headings', height=min(len(rows), 8))
    for column, heading in zip(columns, ('Run', 'mT/m/A', 'RMS [%]', 'R²', 'Peak [%]', 'Surface peak [%]', 'Peak X, Y, Z [mm]')):
        table.heading(column, text=heading)
        table.column(column, width={'candidate': 220, 'surface_xyz': 135, 'surface_peak': 115}.get(column, 85))
    for index, row in enumerate(rows, 1):
        path = Path(row['path'])
        table.insert('', 'end', values=(f'{index}. {path.parent.parent.name}',
                     f"{row['efficiency']:.4f}", f"{row['rms_percent']:.2f}", f"{row['r_squared']:.5f}",
                     f"{row['peak_percent']:.2f}", f"{row['surface_peak_percent']:.2f}",
                     ', '.join(f'{value:.1f}' for value in row['surface_peak_xyz_mm'])))
    table.pack(fill='x')
    result = ('No candidate reached the efficiency floor.' if winner is None else
              f'Lowest RMS above the floor: candidate {rows.index(winner) + 1}')
    ttk.Label(window, text=result, padding=8).pack()
