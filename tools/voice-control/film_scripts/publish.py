"""Copy finished minute scripts (<WORK>/scripts/out/<stem>.script.json) next to the videos (the first folder of
persona.narration.scene.dirs in ../commands.json, e.g. the NAS share) and check every copy byte for byte.
Windows Python (the share is a UNC path):
  python publish.py [stem ...]            copy out/ -> share (every file, or the stems given)
  python publish.py [stem ...] --check    only compare, copy nothing
  python publish.py [stem ...] --pull     share -> out/: take what others added on the share (new variants D, E ...)
  python publish.py [stem ...] --force    copy even over a share file that has variants out/ lacks
A share file with stories that the local one does not have (2026-11-29: variants D and E written by another agent
straight on the share) is never overwritten without --force: publish says SKIP and --pull brings it into out/ first
(the local file it replaces is kept in out/.pulled/). Exit 1 when a copy differs, is missing or was skipped."""
import filecmp, glob, json, os, shutil, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
VC = os.path.dirname(HERE)
WORK = os.environ.get("FILM_SCRIPTS_WORK") or next((p for p in ("F:/sm-audit", "/mnt/f/sm-audit") if os.path.isdir(p)), "F:/sm-audit")
OUT = os.path.join(WORK, "scripts", "out")


def share_dir():
    with open(os.path.join(VC, "commands.json"), encoding="utf-8") as f:
        dirs = json.load(f)["persona"]["narration"]["scene"].get("dirs") or []
    if not dirs:
        sys.exit("commands.json: persona.narration.scene.dirs is empty")
    return dirs[0]


def variants(path):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return set((json.load(f).get("variants") or {}))
    except (OSError, ValueError, AttributeError):
        return set()


def pull(stems, dest):
    """share -> out/ for every script the share has that out/ lacks, or that carries variants out/ does not have, or
    that changed on the share after the local copy was written"""
    files = [os.path.join(dest, s + ".script.json") for s in stems] if stems else sorted(glob.glob(os.path.join(dest, "*.script.json")))
    keep = os.path.join(OUT, ".pulled")
    n = 0
    for src in files:
        if not os.path.isfile(src):
            continue
        dst = os.path.join(OUT, os.path.basename(src))
        if os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False):
            continue
        newer = not os.path.isfile(dst) or os.path.getmtime(src) > os.path.getmtime(dst)
        extra = variants(src) - variants(dst)
        if not (extra or newer):
            continue
        if os.path.isfile(dst):
            os.makedirs(keep, exist_ok=True)
            shutil.copyfile(dst, os.path.join(keep, f"{os.path.basename(dst)}.{time.strftime('%Y%m%d-%H%M%S')}"))
        shutil.copyfile(src, dst)
        n += 1
        print(f"PULL {os.path.basename(src)}" + (f"  (+ {', '.join(sorted(extra))})" if extra else ""))
    print(f"{n} pulled from {dest} into {OUT}")
    return 0


def main(argv):
    check, force = "--check" in argv, "--force" in argv
    stems = [a for a in argv if not a.startswith("--")]
    dest = share_dir()
    if "--pull" in argv:
        return pull(stems, dest)
    files = [os.path.join(OUT, s + ".script.json") for s in stems] if stems else sorted(glob.glob(os.path.join(OUT, "*.script.json")))
    bad = 0
    for src in files:
        if not os.path.isfile(src):
            print("MISSING", src); bad += 1; continue
        dst = os.path.join(dest, os.path.basename(src))
        lost = variants(dst) - variants(src) if os.path.isfile(dst) else set()
        if lost and not force and not check:
            print(f"SKIP {os.path.basename(src)}: the share has variants {', '.join(sorted(lost))} that out/ lacks (--pull first)")
            bad += 1
            continue
        if not check:
            shutil.copyfile(src, dst)
        same = os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False)
        print(("OK   " if same else "DIFF ") + os.path.basename(src))
        bad += not same
    print(f"{len(files) - bad} of {len(files)} identical in {dest}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
