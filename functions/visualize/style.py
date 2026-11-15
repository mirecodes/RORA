import numpy as np
import vedo
from vtkmodules.vtkFiltersHybrid import vtkPolyDataSilhouette

from functions.gui import theme
from functions.utils.config import load_params

# Part colors: label k -> PASTEL[(k - 1) % len]
PASTEL_HEX = ["#66C5CC", "#F6CF71", "#F89C74", "#DCB0F2", "#87C55F", "#9EB9F3",
              "#FE88B1", "#C9DB74", "#8BE0A4", "#B497E7", "#B3B3B3"]
PASTEL = np.array([[int(h[i:i + 2], 16) for i in (1, 3, 5)] for h in PASTEL_HEX], dtype=np.uint8)
BG_RGB = np.array([220, 220, 220], dtype=np.uint8)

# Joint vector states: radius scale, head length scale (colors come from the active theme)
STATE_SHAPE = {
    "Revolute": (1.3, 1.15),
    "Prismatic": (1.3, 1.15),
    "None": (1.0, 1.0),
}
# Unit-length joint arrow; the viewport draws it twice as long as the gizmo arrow, so these are the gizmo's
# shaft radius, head radius and head length (0.025, 0.07, 0.22) times 1.5, halved for the doubled length.
ARROW_SHAFT, ARROW_HEAD_R, ARROW_HEAD_L = 1.5 * 0.025 / 2, 1.5 * 0.07 / 2, 1.5 * 0.22 / 2
OUTLINE = "#ff2d2d"  # silhouette of unselected ('None') joint arrows


def state_color(state: str) -> str:
    t = theme.current()
    return {"Revolute": t.revolute, "Prismatic": t.prismatic}.get(state, t.none)


def pastel(label: int) -> np.ndarray:
    return PASTEL[(int(label) - 1) % len(PASTEL)]


def pastel_hex(label: int) -> str:
    return "#%02x%02x%02x" % tuple(pastel(label))


def label_colors(vert_label, keep=None) -> np.ndarray:
    """Per-vertex RGB: pastel for labels > 0 (or only those in `keep`), light gray otherwise."""
    lab = np.asarray(vert_label, dtype=int)
    rgb = PASTEL[(lab - 1) % len(PASTEL)]
    rgb[~(lab > 0 if keep is None else np.isin(lab, keep))] = BG_RGB
    return rgb


_vector_scale = None  # visualization.vector_scale of the running stage (set by run_stage)


def set_vector_scale(vector_scale: dict | None) -> None:
    """Use the running stage's params (GUI edits included); None falls back to the yml files."""
    global _vector_scale
    _vector_scale = vector_scale


def arrow_params(verts: np.ndarray, scale: float = 1.0):
    """(arrow_len, shaft_rad, head_rad, head_len, sphere_rad) from the scene size,
    scaled by visualization.vector_scale."""
    try:
        vscale = _vector_scale or load_params()["visualization"]["vector_scale"]
        lf, tf = float(vscale["length_factor"]), float(vscale["thickness_factor"])
    except Exception:
        lf, tf = 1.0, 1.0
    lf, tf = lf * scale, tf * scale
    diag = float(np.linalg.norm(verts.max(axis=0) - verts.min(axis=0)))
    arrow_len = (diag * 0.25 if np.isfinite(diag) and diag > 0 else 1.5) * lf
    r = arrow_len * 0.035 * tf
    return arrow_len, r * 3.5, r * 7.5, arrow_len * 0.30, arrow_len * 0.06 * tf


def state_arrow(center, n, state: str, camera, length: float = 1.0) -> list:
    """[pickable joint-vector arrow, its silhouette] styled by state ('None' | 'Revolute' | 'Prismatic').
    The arrow is unit length at `center`; its actor scale is its world length, which the viewport resets
    every frame to keep a constant on-screen size (`length` only holds until the first render).
    The silhouette follows `camera`: red around 'None' arrows (white, growing opaque toward the tip),
    a contrasting shade of the state color around selected ones."""
    s, hs = STATE_SHAPE.get(state, STATE_SHAPE["None"])
    n = np.asarray(n, dtype=float)
    arrow = vedo.Arrow((0, 0, 0), tuple(n), c=state_color(state), shaft_radius=ARROW_SHAFT * s,
                       head_radius=ARROW_HEAD_R * s, head_length=ARROW_HEAD_L * hs).lighting("off")
    arrow.pickable(True)
    arrow.vec_state = state
    if state in ("Revolute", "Prismatic"):
        # the state color pulled toward the text color: a light edge in the dark theme, a dark one in light
        edge = tuple(0.35 * a + 0.65 * b for a, b in zip(theme.rgb(state_color(state)), theme.rgb(theme.current().text)))
    else:
        t = np.clip(arrow.coordinates @ n, 0, 1)  # 0 at the base, 1 at the tip
        arrow.pointcolors = np.column_stack([np.repeat((220 + 35 * t)[:, None], 3, axis=1), 90 + 150 * t])
        edge = OUTLINE
    sil = vtkPolyDataSilhouette()
    sil.SetInputData(arrow.dataset)
    sil.SetCamera(camera)
    sil.SetProp3D(arrow.actor)
    sil.SetEnableFeatureAngle(0)
    outline = vedo.Mesh()
    outline.mapper.SetInputConnection(sil.GetOutputPort())
    outline.mapper.SetResolveCoincidentTopologyToPolygonOffset()
    outline.c(edge).lw(3).lighting("off").pickable(False)
    outline.sil = sil  # keep the filter alive
    objs = [arrow, outline]
    for o in objs:
        o.actor.SetPosition(*np.asarray(center, dtype=float))
        o.actor.SetScale(length)
    return objs
