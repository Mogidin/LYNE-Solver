"""Tunable constants for the LYNE bot.

All values are intentionally theme-independent: the recognizer relies on
geometry and luminance/saturation rather than hard-coded palette colours.
"""

# --- window / capture -------------------------------------------------------
WINDOW_TITLE = "LYNE"

# --- recognition ------------------------------------------------------------
# Background palette is sampled from margin strips inside the frame.
BG_PALETTE_INSET_FRAC = 0.025
BG_PALETTE_BAND_FRAC = 0.11
BG_PALETTE_INSET_MIN = 4
BG_PALETTE_BAND_MIN = 10

# A pixel belongs to a board shape when its RGB distance to both dominant
# background colours exceeds this.
BG_DIST_MIN = 20.0

# A pixel is considered "white" (goal marker / used octagon dot) when every
# channel is above this.
WHITE_MIN_CHANNEL = 195

# Minimum connected-component area as a fraction of the whole image.
MIN_AREA_FRAC = 0.0008

# Minimum bounding-box side as a fraction of the shorter image dimension.
MIN_DIM_FRAC = 0.045

# Reject components whose area / convex-hull-area is below this (text, noise).
MIN_SOLIDITY = 0.85

# Extent (area / bbox area) thresholds used for shape classification.
EXTENT_SQUARE = 0.85
EXTENT_OCTAGON = 0.66
DIAMOND_ASPECT_LO = 0.93
DIAMOND_ASPECT_HI = 1.07

# White inner-blob fraction of a cell's area that marks it as a goal.
GOAL_WHITE_FRAC_LO = 0.02
GOAL_WHITE_FRAC_HI = 0.40

# Octagon slots are counted as holes with at least this many pixels.
SLOT_MIN_AREA = 30

# Colour grouping uses exact RGB for normal cells; goal accents are attached
# to their normal-shade siblings by hue distance.
GOAL_HUE_MAX = 30.0

# Fraction of the axis range used as the gap threshold when clustering
# centroids into grid rows / columns.
GRID_CLUSTER_FRAC = 0.06
GRID_CLUSTER_MIN = 8.0

# --- overlay ----------------------------------------------------------------
OVERLAY_LINE_FRAC = 0.030  # line width as a fraction of grid pitch
OVERLAY_MIN_WIDTH = 2
OVERLAY_TRANSPARENT = "#010203"  # colour-key made fully transparent
PANEL_WIDTH = 320
PANEL_MARGIN = 8

# --- watcher ----------------------------------------------------------------
TICK_MS = 400               # status / solved-board poll interval
EVENT_PUMP_MS = 50          # main-thread dispatcher drain interval
SOLVED_CELL_RADIUS_FRAC = 0.35  # sample radius around a cell centre, x pitch
SOLVED_COLOR_TOL = 12           # per-channel RGB tolerance for a cell colour
SOLVED_CELL_MIN_FRAC = 0.05     # min matching-pixel fraction -> colour present
SOLVED_STABLE_TICKS = 2         # consecutive samples required to clear
