# McGill University FINE 547 Archive (2017)

This directory is an immutable historical snapshot of the original 2017 undergraduate research repository.

## Provenance

- **Institution**: McGill University, Desautels Faculty of Management
- **Course**: FINE 547 (Advanced Finance Seminar)
- **Mentor**: Professor Vihang R. Errunza
- **Author**: Daehyun Kim (`dae.h.kim@mail.mcgill.ca`)
- **Paper Title**: *Empirical Research on Skewness in Individual U.S. Stock Log Returns at Different Investment Time Horizon*
- **Submission Date**: December 1, 2017
- **Original Data Source**: Quandl Wiki EOD Stock Prices (3,194 US firms, 15,153,834 rows x 14 columns, earliest date January 2, 1962, downloaded November 9, 2017; discontinued by Quandl in 2018)
- **Git Snapshot Tag**: `archive-2017-original` (commit `e43ffe7`)

## Preserved Files

| File | Role in 2017 Original |
|---|---|
| `main.pdf` | Final 14-page LaTeX PDF report (December 1, 2017) |
| `main.m` | Primary MATLAB script computing doubling-horizon skewness and proportion statistics |
| `makeFirmsByTicker.m` | Panel pre-processing script splitting `fullData` into `firmsById.mat` (~120 min on a MacBook Air) |
| `double_ih.m` | Helper function summing non-overlapping adjacent log returns |
| `fullDataPlot.png` | Figure 2 from the paper (horizons labeled 2..10 in `log2` days) |
| `fullFirmsPlot.fig` | Interactive MATLAB figure object for the full-horizon spaghetti plot |
| `fullFirmsPlot.jpg` | Figure 1 from the paper (unrestricted horizon spaghetti plot) |
| `README.md` | Original 2022 GitHub README linking to `main.pdf` |
| `.gitignore.original` | Original `.gitignore` (`*.csv`, `*.mat`) |
| `test.txt` | Personal Colemak home-row typing practice artifact (`arst`) preserved as part of the 2017 repo |
| `Icon\r` | macOS Finder custom folder icon marker (0 bytes) preserved intact |
| `SHA256SUMS` | SHA-256 integrity manifest for all standard original files (`Icon\r` verified separately as 0-byte empty hash `e3b0c442...`) |

## Historical Notes

- `main.m` and `makeFirmsByTicker.m` called `load chirp; sound(y,Fs);` so a 2017 MacBook Air would beep across the room after spending ~120 minutes building `firmsById.mat` and ~20 minutes loading `.mat` files into memory.
- Do not edit, reformat, or delete any file in this directory.
