"""Dev: collapse raw user-study sessions into one folder per profile with one entry per object.
`python -m scripts.dev.sort_study` reads export/study and working/study and writes
export/study_sorted and working/study_sorted (both rebuilt from scratch).

A profile is P01..P15 (tutorial sessions are skipped). For each object of the profile, the object
folder is copied from the latest session (by folder timestamp) that contains it. Objects are limited
to the profile's study config (git HEAD plus the working tree, since configs get edited locally to
resume a session), which drops pilot runs of objects the participant was never assigned.
"""
import os
import re
import shutil
import subprocess
import sys

import yaml

# Tutorial sessions are not analysed. A hand-merged session (<date>_merged) sorts after that day's runs.
SESSION_RE = re.compile(r"^(P(\d{2}))_(\d{8}_(?:\d{6}|merged))$")
PAIRS = [("export/study", "export/study_sorted"), ("working/study", "working/study_sorted")]
COUNT_KEYS = ("gui", "axis", "gizmo", "view", "key")


def config_objects(profile):
    """Objects listed in cfgs/study/<P>/<profile>.yml at git HEAD and in the working tree."""
    path = f"cfgs/study/{profile[:3]}/{profile}.yml"
    texts = [subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True).stdout]
    if os.path.exists(path):
        texts.append(open(path, encoding="utf-8").read())
    objs = []
    for t in texts:
        for trial in (yaml.safe_load(t) or {}).get("trials") or []:
            if trial["object"] not in objs:
                objs.append(trial["object"])
    return objs


def pick_sources(src_root, allowed=config_objects):
    """{profile: {object: session_folder}}, latest session wins per object."""
    picks = {}
    for name in sorted(os.listdir(src_root), key=lambda n: SESSION_RE.match(n)[3] if SESSION_RE.match(n) else ""):
        m = SESSION_RE.match(name)
        if not m or not 1 <= int(m[2]) <= 15:
            continue
        profile = m[1]
        objs = allowed(profile)
        for obj in os.listdir(os.path.join(src_root, name)):
            if obj in objs and os.path.isdir(os.path.join(src_root, name, obj)):
                picks.setdefault(profile, {})[obj] = name  # later stamps overwrite earlier ones
    return picks


def merged_session(src_root, profile, sources, order):
    """session.yml built from the source sessions' trial entries, tagged with `source`."""
    trials, study_file = [], None
    for obj in sorted(sources, key=order.index):
        path = os.path.join(src_root, sources[obj], "session.yml")
        if not os.path.exists(path):
            continue
        sess = yaml.safe_load(open(path, encoding="utf-8"))
        study_file = sess.get("study_file", study_file)
        trials += [dict(t, source=sources[obj]) for t in sess["trials"] if t["object"] == obj]
    if not trials:
        return None
    totals = {}
    for t in trials:
        tot = totals.setdefault(t["condition"], {"trials": 0, "duration_s": 0.0, "counts": dict.fromkeys(COUNT_KEYS, 0)})
        tot["trials"] += 1
        tot["duration_s"] = round(tot["duration_s"] + t["duration_s"], 3)
        for k, v in t["counts"].items():
            tot["counts"][k] = tot["counts"].get(k, 0) + v
    return {"participant": profile, "study_file": study_file, "trials": trials, "totals": dict(sorted(totals.items()))}


def sort_study(src_root, dst_root):
    if os.path.exists(dst_root):
        shutil.rmtree(dst_root)  # derived output, always rebuilt
    picks = pick_sources(src_root)
    for profile in sorted(picks):
        sources = picks[profile]
        for obj, sess in sources.items():
            shutil.copytree(os.path.join(src_root, sess, obj), os.path.join(dst_root, profile, obj))
        with open(os.path.join(dst_root, profile, "sources.yml"), "w", encoding="utf-8") as f:
            yaml.safe_dump(dict(sorted(sources.items())), f, sort_keys=False)
        merged = merged_session(src_root, profile, sources, config_objects(profile))
        if merged:
            with open(os.path.join(dst_root, profile, "session.yml"), "w", encoding="utf-8") as f:
                yaml.safe_dump(merged, f, sort_keys=False, default_flow_style=None)
        missing = [o for o in config_objects(profile) if o not in sources]
        print(f"{profile:13s} " + "  ".join(f"{o}<-{s[len(profile) + 1:]}" for o, s in sorted(sources.items()))
              + (f"   MISSING: {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    for src, dst in PAIRS:
        print(f"== {src} -> {dst}")
        sort_study(src, dst)
    sys.exit(0)
