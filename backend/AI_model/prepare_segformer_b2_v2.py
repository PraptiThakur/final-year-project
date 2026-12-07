import ast
import re
import shutil
from pathlib import Path

AI = Path("backend/AI_model")

base = AI / "train_marineguard_segformer.py"
strong = AI / "train_marineguard_segformer_strong.py"

base_target = AI / "train_marineguard_segformer_b2.py"
strong_target = AI / "train_marineguard_segformer_b2_strong.py"

if not base.exists() or not strong.exists():
    raise SystemExit("Required original training files missing")

base_source = base.read_text(encoding="utf-8-sig")
strong_source = strong.read_text(encoding="utf-8-sig")

print("=" * 60)
print("MARINEGUARD SEGFORMER-B2 PREPARATION")
print("=" * 60)

# Upgrade the pretrained model in the base trainer.
pattern = r"(nvidia/(?:segformer|mit)-b)0\b"

base_updated, matches = re.subn(
    pattern,
    lambda m: m.group(1) + "2",
    base_source,
    flags=re.IGNORECASE,
)

if matches == 0:
    print("Could not locate the pretrained B0 identifier.")
    lines = base_source.splitlines()

    for i, line in enumerate(lines):
        if "from_pretrained" in line:
            print("\n".join(lines[max(0, i-12):i+15]))

    raise SystemExit("Model configuration requires inspection")

print("Pretrained architecture upgraded: B0 -> B2")

# Connect the strong trainer to the new B2 base trainer.
strong_updated, imports = re.subn(
    r"\btrain_marineguard_segformer\b",
    "train_marineguard_segformer_b2",
    strong_source,
)

if imports == 0:
    raise SystemExit(
        "Strong trainer imports differ from expected structure."
    )

# Keep B2 checkpoints separate from the working B0 model.
def configure(source):

    replacements = {
        "segformer_b0": "segformer_b2",
        "segformer-b0": "segformer-b2",
        "SegFormer-B0": "SegFormer-B2",
        "SegFormer B0": "SegFormer B2",
        "sentinel1_model": "sentinel1_model_b2",
    }

    for old, new in replacements.items():
        source = source.replace(old, new)

    return source

base_updated = configure(base_updated)
strong_updated = configure(strong_updated)

compile(base_updated, str(base_target), "exec")
compile(strong_updated, str(strong_target), "exec")

# Refuse to overwrite different existing B2 trainers.
for path, source in [
    (base_target, base_updated),
    (strong_target, strong_updated),
]:
    if path.exists():
        if path.read_text(encoding="utf-8-sig") != source:
            raise SystemExit(f"Existing file preserved: {path}")

# Preserve existing dataset split manifests where available.
original_output = AI / "outputs/sentinel1_model"
new_output = AI / "outputs/sentinel1_model_b2"

new_output.mkdir(parents=True, exist_ok=True)

if original_output.exists():
    for file in original_output.rglob("*"):
        if not file.is_file():
            continue

        if not any(
            word in file.name.lower()
            for word in ("split", "manifest", "dataset")
        ):
            continue

        if file.suffix.lower() not in (
            ".json", ".csv", ".txt", ".yaml", ".yml"
        ):
            continue

        destination = new_output / file.relative_to(original_output)
        destination.parent.mkdir(parents=True, exist_ok=True)

        if not destination.exists():
            shutil.copy2(file, destination)
            print("Copied dataset metadata:", file.name)

base_target.write_text(base_updated, encoding="utf-8")
strong_target.write_text(strong_updated, encoding="utf-8")

print("\n=== B2 TRAINING FILES CREATED ===")
print("Base trainer:", base_target)
print("Strong trainer:", strong_target)
print("Output directory:", new_output)
print("Original B0 checkpoint preserved")
print("Python syntax: VALID")

print("\n=== TRAINING ARGUMENTS ===")

for node in ast.walk(ast.parse(strong_updated)):
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_argument"
    ):
        print(ast.unparse(node))

print("\n=== PREPARATION COMPLETE ===")
