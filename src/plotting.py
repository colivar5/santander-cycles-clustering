"""Shared matplotlib set-up: Okabe–Ito colours and a plain style."""
from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OKABE_ITO = ["#0072B2", "#E69F00", "#009E73", "#CC79A7", "#56B4E9", "#D55E00", "#F0E442", "#000000"]


def setup() -> None:
    plt.rcParams.update({
        "figure.dpi": 100, "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.prop_cycle": matplotlib.cycler(color=OKABE_ITO),
        "svg.hashsalt": "42", "pdf.fonttype": 42,
    })


def colours(n: int) -> list[str]:
    """n distinct colours: Okabe–Ito first, then tab20 if more are needed."""
    if n <= len(OKABE_ITO):
        return OKABE_ITO[:n]
    tab = plt.get_cmap("tab20")
    return OKABE_ITO + [matplotlib.colors.to_hex(tab(i % 20)) for i in range(n - len(OKABE_ITO))]
