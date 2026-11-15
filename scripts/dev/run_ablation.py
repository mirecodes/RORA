"""Dev: joint suggestion ablations on finished segmentations, scored by evaluation/ like rora_suggestion.
`python -m scripts.dev.run_ablation [--variants full no_multiplane no_fusion] [--objects box ...]`

Reads working/<object>/ (refined mesh, vertex labels, link meshes) for every object that has
evaluation/data/synthetic/<category>/<object>/rora_suggestion/, and writes the suggestion URDF next to it
in rora_suggestion_<variant>/. Part ids come from the same segmentation, so mapping.yml still applies.

  full           unchanged suggest_bicons: the control the ablations are compared with
  no_multiplane  no multi-plane fit, so a connection only has its single-plane normal vector
  no_fusion      parent -> child unicons only (see one_way_bicons); child -> parent ones are ignored
"""
import argparse
import copy
import glob
import os

import numpy as np
import trimesh
import yaml

from functions.math.connection import unicon_normal
from functions.math.graph import adjacency
from functions.pipeline.articulate import (augment_vectors_for_pairs_with_map, compute_unicons, load_segmented,
                                           prepare_vectors_for_bicons, suggest_bicons)
from functions.utils.urdf import generate_urdf, suggestions_from_bicons
from json_handler import JsonHandler

VARIANTS = ("full", "no_multiplane", "no_fusion")


def one_way_bicons(unicons: list[dict]) -> list[dict]:
    """Each parent -> child unicon on its own, as a bicon with itself on both sides (like the pipeline's
    unpaired unicons). Parent = smaller part id, as in joints_from_bicons; every final tree agrees with it.
    A part pair with only child -> parent unicons gets no connection, so it has no suggestion."""
    return [{"parts": (u["src"], u["dst"]), "a": u, "b": u, "center": u["center"], "normal": unicon_normal(u),
             "cost": 0.0} for u in unicons if u["src"] < u["dst"]]


def suggest(variant: str, art_cfgs: dict, verts, faces, vert_label, parts_num: int) -> list[dict]:
    art_cfgs = copy.deepcopy(art_cfgs)
    if variant == "no_fusion":
        unicons = compute_unicons(verts, faces, parts_num, adjacency(faces, len(verts)), vert_label,
                                  **art_cfgs["axis_estimation"])
        bicons = one_way_bicons(unicons)
        prepare_vectors_for_bicons(bicons)
        augment_vectors_for_pairs_with_map(bicons, min_count=art_cfgs["vector_augment_min_count"])
        return bicons
    if variant == "no_multiplane":
        art_cfgs["axis_estimation"]["method"] = ["single_plane"]  # rbf only feeds the debug view, never a vector
    return suggest_bicons(art_cfgs, verts, faces, vert_label, parts_num)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--variants", nargs="+", choices=VARIANTS, default=list(VARIANTS))
    ap.add_argument("--objects", nargs="+", help="only these objects")
    args = ap.parse_args()

    with open("cfgs/parameters_cfg.yml", encoding="utf-8") as f:
        params = yaml.safe_load(f)  # every object profile has the same articulate section

    for obj_dir in sorted(os.path.dirname(d) for d in glob.glob("evaluation/data/synthetic/*/*/rora_suggestion")):
        name = os.path.basename(obj_dir)
        if args.objects and name not in args.objects:
            continue
        states = JsonHandler(f"working/{name}/attributes/states.json", auto_save=False)
        verts, faces, vert_label, parts_num = load_segmented(states)
        links = {int(k): trimesh.load(p, process=False) for k, p in states.bind.dirs.links.items()}
        for variant in args.variants:
            print(f"[info] {name}: {variant}")
            suggestions = suggestions_from_bicons(suggest(variant, params["articulate"], verts, faces,
                                                          vert_label, parts_num))
            generate_urdf(closed_parts=links, joints=[], out_dir=f"{obj_dir}/rora_suggestion_{variant}",
                          suggestions=suggestions, **params["bind"]["urdf"])
            print(f"[info] {name}: {variant}: {len(suggestions)} suggestions on "
                  f"{len({tuple(s['pair']) for s in suggestions})} part pairs")


if __name__ == "__main__":
    main()
