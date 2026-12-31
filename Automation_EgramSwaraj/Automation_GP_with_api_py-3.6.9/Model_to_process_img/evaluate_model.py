"""
Model Evaluation Script (with PDF support)
-------------------------------------------
Usage:
    python evaluate_model.py --data_dir ./your_data_folder

Optional:
    python evaluate_model.py --data_dir ./your_data_folder --checkpoint best_model.pth

Data folder structure expected:
    your_data_folder/
        invoice/
            doc1.jpg
            doc2.pdf
        passbook/
            scan1.png
            scan2.pdf
        ...
"""

import os
import argparse
from pathlib import Path
from collections import defaultdict

import torch
import torch.nn as nn
from torch.utils.data import Dataset, DataLoader
from torchvision import transforms
from PIL import Image
from tqdm import tqdm

try:
    import timm
except ImportError:
    raise ImportError("Run: pip install timm")

try:
    import fitz  # PyMuPDF
    FITZ_AVAILABLE = True
except ImportError:
    FITZ_AVAILABLE = False
    print("[Warning] PyMuPDF not installed. PDFs will be skipped. Run: pip install pymupdf")

try:
    from sklearn.metrics import classification_report, confusion_matrix
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    print("[Warning] scikit-learn not installed. Run: pip install scikit-learn")

# ── Config ────────────────────────────────────────────────────────────────────

MODEL_NAME  = "efficientnet_b2"
IMG_SIZE    = 260
BATCH_SIZE  = 16
DROPOUT     = 0.3
DEVICE      = "cuda" if torch.cuda.is_available() else "cpu"
NUM_WORKERS = 0  # 0 — custom Dataset ke saath Windows + PDF safe

val_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

SUPPORTED_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".webp", ".pdf"}

# ── Custom Dataset (JPG + PNG + PDF) ─────────────────────────────────────────

class MultiFormatDataset(Dataset):
    """
    ImageFolder jaisa kaam karta hai lekin PDF bhi support karta hai.
    PDF ke liye sirf pehla page use hota hai (same as predict_folder).

    IMPORTANT: checkpoint_classes pass karo taaki class index order
    training ke saath exactly match kare — alphabetical order se
    mismatch ho sakta hai.
    """

    def __init__(self, root: str, transform=None, checkpoint_classes=None):
        self.root      = Path(root)
        self.transform = transform
        self.samples   = []   # list of (file_path, class_idx)
        self.classes   = []
        self.class_to_idx = {}

        # Subfolders = classes
        class_dirs = [
            d for d in self.root.iterdir()
            if d.is_dir() and not d.name.startswith(".")
        ]

        if not class_dirs:
            raise ValueError(f"No class subfolders found in: {root}")

        folder_names = {d.name for d in class_dirs}

        if checkpoint_classes is not None:
            # ✅ Checkpoint ka exact order use karo — training ke saath match karega
            self.classes = list(checkpoint_classes)
            missing = [c for c in self.classes if c not in folder_names]
            extra   = [f for f in folder_names if f not in set(self.classes)]
            if missing:
                print(f"[Warning] Checkpoint classes not found as folders: {missing}")
            if extra:
                print(f"[Warning] Extra folders ignored (not in checkpoint): {extra}")
        else:
            # Fallback: alphabetical — sirf tabhi use ho jab checkpoint na ho
            self.classes = sorted(folder_names)

        self.class_to_idx = {c: i for i, c in enumerate(self.classes)}

        skipped_pdf = 0
        for cls_dir in class_dirs:
            idx = self.class_to_idx[cls_dir.name]
            for f in sorted(cls_dir.rglob("*")):
                if f.suffix.lower() in SUPPORTED_EXTS:
                    if f.suffix.lower() == ".pdf" and not FITZ_AVAILABLE:
                        skipped_pdf += 1
                        continue
                    self.samples.append((f, idx))

        if skipped_pdf:
            print(f"[Warning] {skipped_pdf} PDF files skipped (PyMuPDF not installed)")

        print(f"\nDataset loaded: {len(self.samples)} files | {len(self.classes)} classes")
        counts = defaultdict(int)
        for _, idx in self.samples:
            counts[self.classes[idx]] += 1
        for cls in self.classes:
            print(f"  {cls:<30} {counts[cls]}")

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, index):
        path, label = self.samples[index]

        try:
            if path.suffix.lower() == ".pdf":
                doc  = fitz.open(str(path))
                page = doc[0]
                pix  = page.get_pixmap(dpi=150)
                mode = "RGBA" if pix.alpha else "RGB"
                img  = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                if pix.alpha:
                    img = img.convert("RGB")
                doc.close()
            else:
                img = Image.open(path).convert("RGB")

        except Exception as e:
            print(f"\n[Error loading] {path.name}: {e} — replaced with blank image")
            img = Image.new("RGB", (IMG_SIZE, IMG_SIZE), color=(128, 128, 128))

        if self.transform:
            img = self.transform(img)

        return img, label

# ── Model ─────────────────────────────────────────────────────────────────────

def build_model(num_classes: int) -> nn.Module:
    model = timm.create_model(MODEL_NAME, pretrained=False, drop_rate=DROPOUT)
    in_features = model.classifier.in_features
    model.classifier = nn.Sequential(
        nn.Dropout(DROPOUT),
        nn.Linear(in_features, num_classes)
    )
    return model.to(DEVICE)

# ── Evaluation ────────────────────────────────────────────────────────────────

def evaluate(data_dir: str, checkpoint: str = "best_model.pth"):
    # Load checkpoint
    ckpt    = torch.load(checkpoint, map_location=DEVICE)
    classes = ckpt["classes"]
    model   = build_model(len(classes))
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    # Load dataset — checkpoint ka exact class order pass karo (mismatch fix)
    ds = MultiFormatDataset(data_dir, transform=val_tf, checkpoint_classes=classes)


    loader = DataLoader(
        ds, batch_size=BATCH_SIZE,
        shuffle=False, num_workers=NUM_WORKERS,
        pin_memory=(DEVICE == "cuda")
    )

    all_preds  = []
    all_labels = []

    with torch.no_grad():
        for imgs, labels in tqdm(loader, desc="Evaluating"):
            imgs  = imgs.to(DEVICE)
            preds = model(imgs).argmax(1).cpu().tolist()
            all_preds.extend(preds)
            all_labels.extend(labels.tolist())

    # ── Section 1: Simple True / False Count ─────────────────────────────────
    print("\n" + "═" * 60)
    print("  SECTION 1 — OVERALL TRUE / FALSE COUNT")
    print("═" * 60)

    total   = len(all_labels)
    correct = sum(p == l for p, l in zip(all_preds, all_labels))
    wrong   = total - correct

    print(f"\n  Total files   : {total}")
    print(f"  ✅ Correct     : {correct}  ({100*correct/total:.1f}%)")
    print(f"  ❌ Wrong       : {wrong}   ({100*wrong/total:.1f}%)")

    # Class-wise true/false
    class_correct = defaultdict(int)
    class_wrong   = defaultdict(int)

    for pred, label in zip(all_preds, all_labels):
        cls = classes[label]
        if pred == label:
            class_correct[cls] += 1
        else:
            class_wrong[cls] += 1

    print(f"\n  {'Class':<30} {'✅ Correct':>12} {'❌ Wrong':>10} {'Total':>8} {'Accuracy':>10}")
    print("  " + "─" * 74)

    for cls in classes:
        c   = class_correct[cls]
        w   = class_wrong[cls]
        t   = c + w
        acc = f"{100*c/t:.1f}%" if t > 0 else "N/A"
        print(f"  {cls:<30} {c:>12} {w:>10} {t:>8} {acc:>10}")

    # ── Section 2: Detailed Report ────────────────────────────────────────────
    print("\n" + "═" * 60)
    print("  SECTION 2 — DETAILED CLASSIFICATION REPORT")
    print("═" * 60)

    if SKLEARN_AVAILABLE:
        print("\n" + classification_report(all_labels, all_preds, target_names=classes))

        print("═" * 60)
        print("  CONFUSION MATRIX")
        print("  (Row = Actual Class, Column = Predicted Class)")
        print("═" * 60)

        cm    = confusion_matrix(all_labels, all_preds)
        col_w = 6
        header = "  " + f"{'Actual \\ Pred':<22}" + "".join(f"{c[:col_w]:>{col_w}}" for c in classes)
        print(header)
        print("  " + "─" * len(header))

        for i, row in enumerate(cm):
            print("  " + f"{classes[i]:<22}" + "".join(f"{val:>{col_w}}" for val in row))

        # Wrong predictions detail
        print("\n" + "═" * 60)
        print("  WRONG PREDICTIONS — DETAIL")
        print("  (Kahan model confuse hua)")
        print("═" * 60)

        any_mistake = False
        for i, cls in enumerate(classes):
            row      = cm[i]
            mistakes = [(classes[j], row[j]) for j in range(len(classes)) if i != j and row[j] > 0]
            if mistakes:
                any_mistake = True
                print(f"\n  Actual: {cls}")
                for predicted_as, count in sorted(mistakes, key=lambda x: -x[1]):
                    print(f"    ❌ Predicted as '{predicted_as}' : {count} times")

        if not any_mistake:
            print("\n  🎉 Koi bhi wrong prediction nahi!")

    else:
        print("\n  [scikit-learn not installed — install it for detailed report]")
        print("  Run: pip install scikit-learn")

    print("\n" + "═" * 60)
    print("  Evaluation complete.")
    print("═" * 60 + "\n")


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate trained classifier (JPG + PDF support)")
    parser.add_argument("--data_dir",   required=True,            help="Folder with class subfolders")
    parser.add_argument("--checkpoint", default="best_model.pth", help="Path to .pth checkpoint file")
    args = parser.parse_args()

    evaluate(args.data_dir, args.checkpoint)