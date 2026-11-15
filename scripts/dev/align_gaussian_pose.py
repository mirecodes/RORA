"""Dev: rotate the moving part of an object's input Gaussians into the pose of its input mesh.
`python -m scripts.dev.align_gaussian_pose [microwave bucket]`

microwave and bucket meshes were regenerated at the preprocessing joint_offset (45 deg, 90 deg), but their
Gaussians stayed at an older pose, fitted here against the GT URDF (about 58 deg, 117 deg).

Always reads data/objects/<object>/gaussian_orig.ply (made from gaussian.ply on the first run), so reruns give
the same result. Writes data/objects/<object>/gaussian.ply, working/<object>/meshes/transformed_gaussian.ply,
and redoes the bind stage's part split into export/<object>/gaussian/ and the evaluation copy.
"""
import argparse
import glob
import math
import os
import shutil

import numpy as np
import trimesh
import yaml
import yourdfpy
from json_handler import JsonHandler
from plyfile import PlyData, PlyElement
from scipy.spatial import cKDTree

from functions.pipeline.bind import _assign_parts_knn3, _get_positions, _slice_vertex_in_ply
from functions.pipeline.transform import _rotate_gaussian_quats

# object: (joint moved by the preprocessing offset, Gaussian pose in degrees to search around)
OBJECTS = {"microwave": ("joint_0", 58.0), "bucket": ("joint_0", 117.0)}


class MovingPart:
    """Surface samples of a GT URDF, split into the part `joint` moves and the rest."""

    def __init__(self, name: str, joint: str):
        self.joint = joint
        self.model = yourdfpy.URDF.load(f"data/preprocess/partnet_v0/{name}/mobility.urdf",
                                        build_scene_graph=True, load_meshes=True)
        for j in self.model.joint_map.values():
            j.limit = None
        graph = self.model.scene.graph
        at_0, at_30 = self.poses(0.0), self.poses(30.0)
        self.moving = [n for n in at_0 if not np.allclose(at_0[n], at_30[n])]
        self.fixed = [n for n in at_0 if n not in self.moving]
        np.random.seed(0)
        self.points = {n: np.asarray(self.model.scene.geometry[graph[n][1]].sample(max(200, 40000 // len(at_0))))
                       for n in at_0}

    def poses(self, deg: float) -> dict:
        self.model.update_cfg({self.joint: math.radians(deg)})
        graph = self.model.scene.graph
        return {n: graph.get(n)[0].copy() for n in graph.nodes_geometry}

    def surface(self, deg: float, nodes: list) -> np.ndarray:
        poses = self.poses(deg)
        return np.vstack([trimesh.transform_points(self.points[n], poses[n]) for n in nodes])

    def motion(self, from_deg: float, to_deg: float) -> np.ndarray:
        """World transform of the moving part between two joint states."""
        n = self.moving[0]
        return self.poses(to_deg)[n] @ np.linalg.inv(self.poses(from_deg)[n])


def fit_pose(part: MovingPart, xyz: np.ndarray, guess: float) -> tuple[float, np.ndarray]:
    """(joint state in degrees, mask of the Gaussians on the moving part)."""
    deg = guess
    for _ in range(2):
        mask = (cKDTree(part.surface(deg, part.moving)).query(xyz)[0]
                < cKDTree(part.surface(deg, part.fixed)).query(xyz)[0])
        grid = np.arange(deg - 3.0, deg + 3.01, 0.25)
        deg = float(grid[np.argmin([cKDTree(part.surface(a, part.moving)).query(xyz[mask])[0].mean() for a in grid])])
    return deg, mask


def rotate_rows(data: np.ndarray, mask: np.ndarray, T: np.ndarray) -> None:
    """Apply rigid T to the selected Gaussians in place: positions, normals, orientations.
    ponytail: f_rest is not rotated, like transform.py; the evaluation renderer reads f_dc only. Rotate the SH
    bands if a view-dependent viewer shows the moved part."""
    el = PlyElement.describe(data[mask], "vertex")
    for names, t in ((("x", "y", "z"), T[:3, 3]), (("nx", "ny", "nz"), 0.0)):
        v = np.stack([el[n] for n in names], axis=1).astype(np.float64) @ T[:3, :3].T + t
        for i, n in enumerate(names):
            el[n] = v[:, i].astype(el[n].dtype)
    _rotate_gaussian_quats(el, T[:3, :3])
    data[mask] = el.data


def split_parts(ply: PlyData, name: str, bind_cfgs: dict, out_dirs: list[str]) -> None:
    """The bind stage's part split: z-cut, KNN against the labelled mesh, one PLY per part."""
    states = JsonHandler(f"working/{name}/attributes/states.json", auto_save=False)
    mesh = trimesh.load(states.refine.dirs.mesh, process=False)
    labels = np.load(states.segment.dirs.vert_label)
    xyz = _get_positions(ply["vertex"].data)
    keep = xyz[:, 2] >= bind_cfgs["z_cut_rel"] * float(np.linalg.norm(mesh.bounds[1] - mesh.bounds[0]))
    assigned = np.full(len(xyz), -1, dtype=np.int32)
    assigned[keep] = _assign_parts_knn3(mesh, labels, xyz[keep], k=bind_cfgs["k_neighbors"],
                                        max_dist_rel=bind_cfgs["max_dist_rel"])
    for part in np.unique(assigned[assigned != -1]):
        rows = np.nonzero(assigned == part)[0]
        print(f"[info] {name}: part {part}: {len(rows)} Gaussians")
        for out_dir in out_dirs:
            _slice_vertex_in_ply(ply, rows).write(os.path.join(out_dir, f"gaussian_{int(part)}.ply"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("objects", nargs="*", default=list(OBJECTS), help=f"default: {' '.join(OBJECTS)}")
    args = ap.parse_args()

    with open("cfgs/parameters_cfg.yml", encoding="utf-8") as f:
        bind_cfgs = yaml.safe_load(f)["bind"]
    with open("cfgs/partnet_v0_preprocessing/partnet_v0_preprocessing_cfg.yml", encoding="utf-8") as f:
        preprocessing = yaml.safe_load(f)["objects"]

    for name in args.objects:
        joint, guess = OBJECTS[name]
        source, original = f"data/objects/{name}/gaussian.ply", f"data/objects/{name}/gaussian_orig.ply"
        if not os.path.exists(original):
            shutil.copy2(source, original)
        ply = PlyData.read(original)
        data = ply["vertex"].data
        part = MovingPart(name, joint)
        mesh_deg = float(preprocessing[name]["joint_offset"][joint])
        deg, mask = fit_pose(part, _get_positions(data), guess)
        print(f"[info] {name}: {int(mask.sum())}/{len(data)} Gaussians move from {deg} to {mesh_deg} deg")

        rotate_rows(data, mask, part.motion(deg, mesh_deg))
        ply.write(source)
        shutil.copy2(source, f"working/{name}/meshes/transformed_gaussian.ply")  # the transform stage is identity here
        split_parts(ply, name, bind_cfgs, [f"export/{name}/gaussian",
                                           *glob.glob(f"evaluation/data/synthetic/*/{name}/rora_refinement/gaussian")])


if __name__ == "__main__":
    main()
