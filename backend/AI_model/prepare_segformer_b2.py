import ast
import shutil
from pathlib import Path

AI = Path("backend/AI_model")

source_path = AI / "train_marineguard_segformer_strong.py"
target_path = AI / "train_marineguard_segformer_b2_strong.py"

if not source_path.exists():
    raise SystemExit("Original SegFormer trainer not found")

source = source_path.read_text(encoding="utf-8-sig")

old_model = "nvidia/segformer-b0-finetuned-ade-512-512"
new_model = "nvidia/segformer-b2-finetuned-ade-512-512"

if old_model not in source:
    raise SystemExit("Unexpected pretrained model configuration")

if "marineguard_segformer_b0_strong.pt" not in source:
    raise SystemExit("Unexpected checkpoint configuration")

if "sentinel1_model" not in source:
    raise SystemExit("Unexpected output directory configuration")

updated = source.replace(old_model, new_model)

replacements = {
    "segformer_b0": "segformer_b2",
    "segformer-b0": "segformer-b2",
    "SegFormer-B0": "SegFormer-B2",
    "SegFormer B0": "SegFormer B2",
    "sentinel1_model": "sentinel1_model_b2",
}

for old, new in replacements.items():
    updated = updated.replace(old, new)

compile(updated, str(target_path), "exec")

baseline = AI / "outputs/sentinel1_model"
new_output = AI / "outputs/sentinel1_model_b2"

# Preserve dataset manifests and configuration files.
# Do not copy the original model weights.
if baseline.exists() and not new_output.exists():
    shutil.copytree(
        baseline,
        new_output,
        ignore=shutil.ignore_patterns(
            "*.pt",
            "*.pth",
            "*.ckpt",
            "*.safetensors",
        ),
    )

new_output.mkdir(parents=True, exist_ok=True)

if target_path.exists():
    raise SystemExit(
        "B2 trainer already exists. Existing file preserved."
    )

target_path.write_text(updated, encoding="utf-8")

tree = ast.parse(updated)

print("\n=== MARINEGUARD SEGFORMER-B2 ===")
print("Original trainer preserved:", source_path)
print("New trainer:", target_path)
print("Pretrained model:", new_model)
print("Output directory:", new_output)
print("Python syntax: VALID")

print("\nSupported training arguments:")

for node in ast.walk(tree):
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "add_argument"
    ):
        print(ast.unparse(node))

print("\n=== B2 TRAINER CREATED ===")
