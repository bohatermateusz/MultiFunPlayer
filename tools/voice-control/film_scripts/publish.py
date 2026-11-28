"""Copy finished minute scripts (<WORK>/scripts/out/<stem>.script.json) next to the videos (the first folder of
persona.narration.scene.dirs in ../commands.json, e.g. the NAS share) and check every copy byte for byte.
Windows Python (the share is a UNC path):  python publish.py [stem ...] [--check]
  no stems  -> every file in out/;  --check -> only compare, copy nothing.  Exit 1 when a copy differs or is missing."""
import filecmp, glob, json, os, shutil, sys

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


def main(argv):
    check = "--check" in argv
    stems = [a for a in argv if not a.startswith("--")]
    files = [os.path.join(OUT, s + ".script.json") for s in stems] if stems else sorted(glob.glob(os.path.join(OUT, "*.script.json")))
    dest = share_dir()
    bad = 0
    for src in files:
        if not os.path.isfile(src):
            print("MISSING", src); bad += 1; continue
        dst = os.path.join(dest, os.path.basename(src))
        if not check:
            shutil.copyfile(src, dst)
        same = os.path.isfile(dst) and filecmp.cmp(src, dst, shallow=False)
        print(("OK   " if same else "DIFF ") + os.path.basename(src))
        bad += not same
    print(f"{len(files) - bad} of {len(files)} identical in {dest}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
