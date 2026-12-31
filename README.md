# LYNE Puzzle Solver

A Windows helper for the LYNE puzzle game. It recognizes a puzzle from the screen, solves it, and draws the solution directly over the game window.

<div align="center">

![demo](demo.png)

</div>

## Features

- Works from screen pixels only — no game files or process memory are read.
- Recognizes the board layout, triangles, squares, diamonds, octagons, goal markers, and octagon capacities.
- Geometry-based, theme-independent recognition with no per-puzzle configuration.
- Constraint-based solver that respects every board rule and reports solve time and search nodes.
- Transparent, click-through overlay with solution lines and a compact control panel.
- Tracks the game window position and state, and handles Windows display scaling.
- Clears the overlay automatically once the puzzle is solved in the game.

## How it works

### Board recognition

The recognizer samples the dominant background colours from strips around the image edges, then separates the board shapes from the background using colour distance. Candidate shapes are filtered by size, position and shape quality, classified as triangles, squares, diamonds or octagons, and checked for white goal accents. Octagon capacities are determined by counting their inner slots. Non-octagon cells are grouped by shape, with one representative body colour stored per group, and cell centres are clustered into rows and columns to recover the grid.

### Solving

The board is modelled as a graph of grid cells. Each group must form a single path between its two goal cells that visits all cells in that group. Octagons are neutral cells with a shared traversal capacity, each edge can be used only once, and crossing diagonal edges are mutually exclusive.

The solver uses depth-first backtracking with constraint pruning: it checks available moves and remaining capacities, verifies that unfinished groups and octagons stay connected, and tries different group orderings under staged search limits.

### Overlay

The overlay is a transparent, click-through layer positioned over the game's client area, with a separate interactive panel for solving, clearing and quitting. It draws the solution along recognized cell centres and is excluded from recognition and solved-state checks. The game window is monitored so the overlay stays aligned, and disappearance of the board colours marks the puzzle as solved.

## Requirements

- Windows 10 or 11.
- LYNE running in **windowed mode**.
- No Python installation is required to run the standalone executable.
- To run from source or build locally: Python 3.14 with Tk support, plus the packages pinned in `requirements.txt`. PyInstaller is installed separately for builds.

## Usage

1. Start LYNE in windowed mode and keep the game window visible.
2. Run `LYNE Solver.exe`.
3. Click **Solve it** in the overlay panel. The solution is drawn over the board, and the panel reports the grid size, solve time and search nodes.
4. Click **Clear** to hide the solution, or **×** to quit. When the puzzle is completed in the game, the overlay clears automatically.

### Running from source

From the repository root:

```bat
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe src\main.py
```

## Building

```bat
py -3 -m venv .venv
.venv\Scripts\pip install -r requirements.txt pyinstaller
build.bat
```

The executable is written to `dist\LYNE Solver.exe`.

## Tests

Run the offline checks from the repository root after installing the requirements:

```bat
.venv\Scripts\python.exe src\tests\test_offline.py
.venv\Scripts\python.exe src\tests\test_stress.py
```

To inspect recognition and solving on a single screenshot:

```bat
.venv\Scripts\python.exe src\debug_offline.py src\images\B25.png
```
