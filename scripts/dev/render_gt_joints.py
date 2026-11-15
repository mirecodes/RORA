"""Dev: every object's GT joints, for the user study. `python -m scripts.dev.render_gt_joints [object ...]` writes
cfgs/study/gt_joints/<name>.png   GT joints on our voxelized input mesh (data/objects/<name>/mesh.ply), two views
cfgs/study/gt_joints/<name>.txt   type, origin and axis of each GT joint
cfgs/study/gt_joints/videos/<name>.mp4   view 2, each joint in turn: pose -> +-45 deg -> pose (GT part meshes)

The voxel mesh is the GT URDF posed at its `joint_offset` and turned by `voxel.rotation_deg`
(cfgs/partnet_v0_preprocessing/partnet_v0_preprocessing_cfg.yml, voxel_remeshing.py), so the GT joints read
at that same pose are already in the mesh frame. The fused voxel mesh cannot move, so the videos show the GT
URDF's own part meshes at the same pose. Arrows have a head at each end (the axis sign carries no meaning, the
metric ignores it too); color = joint type (revolute/continuous yellow, prismatic blue).
Videos need an ffmpeg binary: imageio_ffmpeg in this venv or in evaluation/.venv, or $FFMPEG.
"""
import glob
import os
import subprocess
import sys

import numpy as np
import vedo
import yaml
from PIL import Image
from vtkmodules.vtkCommonMath import vtkMatrix4x4
from yourdfpy import URDF

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CFG = os.path.join(ROOT, "cfgs", "partnet_v0_preprocessing", "partnet_v0_preprocessing_cfg.yml")
OUT = os.path.join(ROOT, "cfgs", "study", "gt_joints")
REVOLUTE = ("revolute", "continuous")
COLORS = {"revolute": "#ffc531", "prismatic": "#4f9dff"}  # brighter takes on the GUI's joint colors
VIEWS = ((-35, 25), (145, 25))  # (azimuth, elevation) in deg from the +X side
SIZE = (900, 900)
FPS, MOVE_FRAMES, HOLD_FRAMES = 30, 60, 10
TURN_DEG, SLIDE_FRACTION = 45.0, 0.5  # prismatic: this fraction of the free travel (no limits: of 0.4 x diagonal)
# GT joints left out: their part is not separate in our voxelized mesh
SKIP_JOINTS = {"toilet": {"joint_0"}}  # flush lever


def load_robot(name: str, meshes: bool) -> URDF:
    return URDF.load(os.path.join(ROOT, "data", "preprocess", "partnet_v0", name, "mobility.urdf"),
                     load_meshes=meshes, build_scene_graph=True)


def to_cfg(robot: URDF, values: dict) -> dict:
    """{joint: deg for revolute, m for prismatic} -> yourdfpy cfg (rad / m), actuated joints only."""
    return {k: np.deg2rad(float(v)) if robot.joint_map[k].type in REVOLUTE else float(v)
            for k, v in values.items() if k in robot.actuated_joint_names}


def rot_z(deg: float) -> np.ndarray:
    c, s = np.cos(np.radians(deg)), np.sin(np.radians(deg))
    return np.array([[c, -s, 0, 0], [s, c, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]])


def joint_axes(robot: URDF, Rz: np.ndarray) -> list[tuple[str, str, np.ndarray, np.ndarray]]:
    """[(joint name, type, origin, unit axis)] of the movable joints at the robot's current cfg."""
    out = []
    for jn, j in robot.joint_map.items():
        if j.type not in REVOLUTE + ("prismatic",):
            continue
        T = Rz @ robot.get_transform(j.parent) @ j.origin  # world frame of the joint (child motion excluded)
        axis = T[:3, :3] @ np.asarray(j.axis if j.axis is not None else [1.0, 0.0, 0.0], float)
        out.append((jn, j.type, T[:3, 3], axis / np.linalg.norm(axis)))
    return out


def axis_arrows(joints, length: float) -> list:
    """Two half arrows from the segment's middle (origin -> origin + length * axis): a head at each end, and no
    shaft running through the other head. Stubby: radii and head length are relative to the half length."""
    out = []
    for _, jt, o, n in joints:
        color = COLORS["revolute" if jt in REVOLUTE else "prismatic"]
        mid = o + 0.5 * length * n
        for end in (o + length * n, o):
            arrow = vedo.Arrow(mid, end, c=color, shaft_radius=0.07, head_radius=0.18, head_length=0.28, res=32)
            p = arrow.properties  # vedo's lighting("off") keeps ambient 0.3 + diffuse 0.4: 70% of the color
            p.LightingOn()
            p.SetAmbient(0.75)
            p.SetDiffuse(0.35)
            p.SetSpecular(0.0)
            out.append(arrow)
    return out


def labels(plt, joints, length: float) -> list:
    """2D labels at each arrow tip's screen position (3D text followers swing about the world origin)."""
    out = []
    w, h = plt.window.GetSize()
    for jn, _, o, n in joints:
        plt.renderer.SetWorldPoint(*(o + length * 1.08 * n), 1.0)
        plt.renderer.WorldToDisplay()
        x, y, _ = plt.renderer.GetDisplayPoint()
        out.append(vedo.Text2D(jn, pos=(min(max(x / w, 0.02), 0.85), min(max(y / h, 0.03), 0.97)), s=1.1,
                               c="#1d2027", bg="#ffffff", alpha=0.7, font="Arial"))
    return out


def view_plotter(center, view) -> vedo.Plotter:
    plt = vedo.Plotter(offscreen=True, size=SIZE, bg="white")
    a, e = np.radians(view[0]), np.radians(view[1])
    plt.camera.SetFocalPoint(*center)
    plt.camera.SetPosition(*(center + np.array([np.cos(e) * np.cos(a), np.cos(e) * np.sin(a), np.sin(e)])))
    plt.camera.SetViewUp(0, 0, 1)
    return plt


def fit(plt, zoom: float) -> None:
    plt.renderer.ResetCamera()  # keeps the direction, fits every actor
    plt.camera.Zoom(zoom)
    plt.render()


def render_image(name: str, offset: dict, rotation: float) -> str:
    mesh = vedo.Mesh(os.path.join(ROOT, "data", "objects", name, "mesh.ply")).c("#b9bec7").alpha(0.35)
    robot = load_robot(name, meshes=False)
    robot.update_cfg(to_cfg(robot, offset))
    joints = [j for j in joint_axes(robot, rot_z(rotation)) if j[0] not in SKIP_JOINTS.get(name, ())]
    diag = float(np.linalg.norm(np.ptp(mesh.vertices, axis=0)))
    length = 0.4 * diag
    shots = []
    for view in VIEWS:
        plt = view_plotter(mesh.center_of_mass(), view)
        plt.show(mesh, *axis_arrows(joints, length), resetcam=False, interactive=False)
        fit(plt, 1.15)
        plt.add(*labels(plt, joints, length))
        plt.render()
        shots.append(Image.fromarray(plt.screenshot(asarray=True)))
        plt.close()
    w, h = shots[0].size
    sheet = Image.new("RGB", (w * len(shots), h), "white")
    for i, s in enumerate(shots):
        sheet.paste(s, (i * w, 0))
    path = os.path.join(OUT, f"{name}.png")
    sheet.save(path)
    lines = [f"{name}  (GT joints on the voxel mesh, pose = joint_offset)"]
    lines += [f"{jn}: {jt}  origin {np.round(o, 3).tolist()}  axis {np.round(n, 3).tolist()}" for jn, jt, o, n in joints]
    with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8") as f:
        f.write("\n".join(lines or ["no movable GT joints"]) + "\n")
    return path


def motion(joint, base: float, diag: float) -> float:
    """Signed swing from `base` (deg / m): TURN_DEG (prismatic: SLIDE_FRACTION of the free travel) toward the
    side with more room inside the joint limits."""
    lim = joint.limit
    lo, hi = (lim.lower, lim.upper) if lim is not None and lim.lower is not None and lim.upper is not None \
        and lim.upper > lim.lower else (None, None)
    if joint.type in REVOLUTE:
        if lo is None or joint.type == "continuous":
            return TURN_DEG
        up, down = np.degrees(hi) - base, base - np.degrees(lo)
        return min(TURN_DEG, up) if up >= down else -min(TURN_DEG, down)
    if lo is None:
        return SLIDE_FRACTION * 0.4 * diag
    up, down = hi - base, base - lo
    return SLIDE_FRACTION * up if up >= down else -SLIDE_FRACTION * down


def ffmpeg_exe() -> str:
    if os.environ.get("FFMPEG"):
        return os.environ["FFMPEG"]
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        found = glob.glob(os.path.join(ROOT, "evaluation", ".venv", "lib", "python*", "site-packages",
                                       "imageio_ffmpeg", "binaries", "ffmpeg*"))
        if not found:
            raise RuntimeError("no ffmpeg: install imageio-ffmpeg or set $FFMPEG")
        return found[0]


def render_video(name: str, offset: dict, rotation: float) -> str:
    robot = load_robot(name, meshes=True)
    base = {k: float(v) for k, v in offset.items() if k in robot.actuated_joint_names}
    robot.update_cfg(to_cfg(robot, base))
    Rz = rot_z(rotation)
    skip = SKIP_JOINTS.get(name, set())
    parts = []  # (vedo mesh in its link frame, scene node); one per graph node, as links may share a geometry
    for node in robot.scene.graph.nodes_geometry:
        geom = robot.scene.geometry[robot.scene.graph.get(node)[1]]
        m = vedo.Mesh([np.asarray(geom.vertices), np.asarray(geom.faces)]).c("#b9bec7").alpha(0.35)
        parts.append((m, node))

    def pose(values: dict):
        robot.update_cfg(to_cfg(robot, values))
        for m, node in parts:
            M = vtkMatrix4x4()
            M.DeepCopy((Rz @ robot.scene.graph.get(node)[0]).ravel().tolist())
            m.actor.SetUserMatrix(M)
        return [j for j in joint_axes(robot, Rz) if j[0] not in skip]

    lo, hi = robot.scene.bounds
    diag, center = float(np.linalg.norm(hi - lo)), (Rz[:3, :3] @ ((lo + hi) / 2))
    length = 0.4 * diag
    plt = view_plotter(center, VIEWS[1])
    joints = pose(base)
    arrows = axis_arrows(joints, length)
    plt.show(*[m for m, _ in parts], *arrows, resetcam=False, interactive=False)
    fit(plt, 0.95)  # a little room for the moving parts

    path = os.path.join(OUT, "videos", f"{name}.mp4")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    w, h = plt.window.GetSize()
    enc = subprocess.Popen([ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                            "-s", f"{w}x{h}", "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-crf", "23", path], stdin=subprocess.PIPE)
    overlay = []
    for jn, j in robot.joint_map.items():
        if jn not in robot.actuated_joint_names or jn in skip:
            continue
        b = base.get(jn, 0.0)
        amp = motion(j, b, diag)
        unit = "deg" if j.type in REVOLUTE else "m"
        title = f"{name} · {jn} ({j.type}): {b:g} -> {b + amp:.3g} -> {b:g} {unit}"
        for k in range(MOVE_FRAMES + HOLD_FRAMES):
            s = np.sin(np.pi * min(k / MOVE_FRAMES, 1.0))  # 0 -> 1 -> 0, eased
            joints = pose({**base, jn: b + amp * s})
            plt.remove(*arrows, *overlay)
            arrows = axis_arrows(joints, length)
            plt.add(*arrows)
            plt.render()
            overlay = labels(plt, joints, length) + [vedo.Text2D(title, pos="top-left", s=1.0, c="#1d2027",
                                                                 font="Arial")]
            plt.add(*overlay)
            plt.render()
            frame = plt.screenshot(asarray=True)
            enc.stdin.write(np.ascontiguousarray(frame[:h, :w, :3]).tobytes())
    enc.stdin.close()
    if enc.wait() != 0:
        raise RuntimeError(f"ffmpeg failed for {name}")
    plt.close()
    return path


def main(names: list[str]) -> None:
    with open(CFG, encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    objects = cfg["objects"]
    os.makedirs(OUT, exist_ok=True)
    for name in names or list(objects):
        if not os.path.exists(os.path.join(ROOT, "data", "objects", name, "mesh.ply")):
            print(f"[skip] {name}: no data/objects/{name}/mesh.ply")
            continue
        entry = objects[name] or {}
        offset = entry.get("joint_offset") or {}
        rotation = float({**cfg["voxel"], **(entry.get("voxel") or {})}.get("rotation_deg", 0))
        print(f"[saved] {os.path.relpath(render_image(name, offset, rotation), ROOT)}")
        print(f"[saved] {os.path.relpath(render_video(name, offset, rotation), ROOT)}")


if __name__ == "__main__":
    main(sys.argv[1:])
