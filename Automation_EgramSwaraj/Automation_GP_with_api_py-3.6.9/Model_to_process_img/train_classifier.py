"""
Document Image Classifier - EfficientNet Fine-tuning
Classes: Bill, Blank, Image, muster_Roll, News Paper, Other, Screen Shot
# TODO: When retraining from scratch or finetuning, make sure dataset folder name is 'muster_Roll' (or matches desired label).

────────────────────────────────────────────────────
INSTALL
────────────────────────────────────────────────────
    pip install torch torchvision timm scikit-learn pillow tqdm pymupdf

────────────────────────────────────────────────────
MODES
────────────────────────────────────────────────────

1. TRAIN (fresh training from scratch)
    python train_classifier.py --mode train --data_dir ./your_data_folder
    python train_classifier.py --mode train --data_dir ./data --epochs 30 --batch_size 32

2. FINE-TUNE (continue training existing best_model.pth with new/additional data)
    python train_classifier.py --mode finetune --data_dir ./new_dataset
    python train_classifier.py --mode finetune --data_dir ./new_dataset --epochs 10 --lr 0.00005
    # Note: new dataset must have same class folder names as original training

3. EVALUATE
    python train_classifier.py --mode eval --data_dir ./your_data_folder

4. PREDICT single image or PDF
    python train_classifier.py --mode predict --image path/to/image.jpg
    python train_classifier.py --mode predict --image path/to/doc.pdf

5. CLASSIFY single file → copy to sorted output folder
    python train_classifier.py --mode classify_file --image path/to/doc.pdf
    python train_classifier.py --mode classify_file --image ./invoice.jpg --output_dir ./sorted --threshold 75

6. PREDICT full folder → sorted subfolders + CSV
    python train_classifier.py --mode predict_folder --input_dir ./test --output_dir ./sorted_output --threshold 80

    or 
    
    python train_classifier.py --mode predict_folder \\
        --input_dir ./new_files \\
        --output_dir ./sorted_output \\
        --output_csv results.csv \\
        --threshold 80
"""

import os
import shutil
import argparse
import csv
import json
import multiprocessing
from pathlib import Path

import torch
import torch.nn as nn
from torch.utils.data import DataLoader, WeightedRandomSampler
from torchvision import transforms, datasets
from PIL import Image
from tqdm import tqdm

# fitz (PyMuPDF) optional
try:
    import fitz
    FITZ_AVAILABLE = True
except ImportError:
    FITZ_AVAILABLE = False
    print("[Warning] PyMuPDF not installed. PDF support disabled. Run: pip install pymupdf")

try:
    import timm
except ImportError:
    raise ImportError("Run: pip install timm")

# ── Config ────────────────────────────────────────────────────────────────────

MODEL_NAME  = "efficientnet_b2"
IMG_SIZE    = 260
BATCH_SIZE  = 16
EPOCHS      = 20
LR          = 1e-4
LR_BACKBONE = 1e-5
DROPOUT     = 0.3
DEVICE      = "cuda" if torch.cuda.is_available() else "cpu"
CHECKPOINT  = "best_model.pth"
LABEL_MAP   = "label_map.json"
NUM_WORKERS = 0 if os.name == "nt" else 2

# Low-confidence folder name — images jahan model sure nahi hai
LOW_CONF_FOLDER = "_low_confidence"

# ── Transforms ────────────────────────────────────────────────────────────────

train_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE + 20, IMG_SIZE + 20)),
    transforms.RandomCrop(IMG_SIZE),
    transforms.RandomHorizontalFlip(),
    transforms.RandomRotation(10),
    transforms.ColorJitter(brightness=0.3, contrast=0.3, saturation=0.2),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

val_tf = transforms.Compose([
    transforms.Resize((IMG_SIZE, IMG_SIZE)),
    transforms.ToTensor(),
    transforms.Normalize([0.485, 0.456, 0.406], [0.229, 0.224, 0.225]),
])

# ── Model ─────────────────────────────────────────────────────────────────────

def build_model(num_classes: int) -> nn.Module:
    model = timm.create_model(MODEL_NAME, pretrained=True, drop_rate=DROPOUT)
    in_features = model.classifier.in_features
    model.classifier = nn.Sequential(
        nn.Dropout(DROPOUT),
        nn.Linear(in_features, num_classes)
    )
    return model.to(DEVICE)

# ── PDF Conversion ────────────────────────────────────────────────────────────

def convert_pdfs_to_jpg(data_dir: str):
    if not FITZ_AVAILABLE:
        print("[Skip] PyMuPDF not available, skipping PDF conversion.")
        return

    print("\nConverting PDFs to JPG...")
    pdf_count = 0
    for pdf_file in Path(data_dir).rglob("*.pdf"):
        try:
            doc = fitz.open(str(pdf_file))
            for page_num in range(len(doc)):
                page    = doc[page_num]
                pix     = page.get_pixmap(dpi=150)
                jpg_path = pdf_file.parent / f"{pdf_file.stem}_page_{page_num + 1}.jpg"
                if not jpg_path.exists():
                    pix.save(str(jpg_path))
            doc.close()
            pdf_count += 1
            print(f"  Converted: {pdf_file.name}")
        except Exception as e:
            print(f"  Error: {pdf_file.name} -> {e}")
    print(f"PDF conversion complete. PDFs processed: {pdf_count}")

# ── Dataset helpers ───────────────────────────────────────────────────────────

def load_datasets(data_dir: str):
    data_dir = Path(data_dir)

    train_full_ds = datasets.ImageFolder(data_dir, transform=train_tf)
    val_full_ds   = datasets.ImageFolder(data_dir, transform=val_tf)

    n       = len(train_full_ds)
    val_n   = max(1, int(0.2 * n))
    train_n = n - val_n

    generator     = torch.Generator().manual_seed(42)
    indices       = torch.randperm(n, generator=generator).tolist()
    train_indices = indices[:train_n]
    val_indices   = indices[train_n:]

    train_ds = torch.utils.data.Subset(train_full_ds, train_indices)
    val_ds   = torch.utils.data.Subset(val_full_ds,   val_indices)

    targets        = [train_full_ds.targets[i] for i in train_indices]
    targets_tensor = torch.tensor(targets)
    class_counts   = torch.bincount(targets_tensor, minlength=len(train_full_ds.classes))
    weights        = 1.0 / class_counts.float().clamp(min=1)
    sample_weights = weights[targets_tensor]
    sampler        = WeightedRandomSampler(sample_weights, len(sample_weights), replacement=True)

    train_loader = DataLoader(
        train_ds, batch_size=BATCH_SIZE,
        sampler=sampler, num_workers=NUM_WORKERS, pin_memory=(DEVICE == "cuda")
    )
    val_loader = DataLoader(
        val_ds, batch_size=BATCH_SIZE,
        shuffle=False, num_workers=NUM_WORKERS, pin_memory=(DEVICE == "cuda")
    )

    print(f"\nDataset: {n} images | {len(train_full_ds.classes)} classes")
    for cls, count in zip(train_full_ds.classes, class_counts.tolist()):
        print(f"  {cls:<30} {count}")

    return train_loader, val_loader, train_full_ds.classes

# ── Training ──────────────────────────────────────────────────────────────────

def train(data_dir: str):
    convert_pdfs_to_jpg(data_dir)
    train_loader, val_loader, classes = load_datasets(data_dir)
    num_classes = len(classes)

    # TODO: PyTorch ImageFolder sorts folders alphabetically. Ensure folder names preserve expected indices.
    label_map = {i: c for i, c in enumerate(classes)}
    with open(LABEL_MAP, "w") as f:
        json.dump(label_map, f, indent=2)
    print(f"\nLabel map saved → {LABEL_MAP}")

    model = build_model(num_classes)

    backbone_params = [p for n, p in model.named_parameters() if "classifier" not in n]
    head_params     = list(model.classifier.parameters())

    optimizer = torch.optim.AdamW([
        {"params": backbone_params, "lr": LR_BACKBONE},
        {"params": head_params,     "lr": LR},
    ], weight_decay=1e-4)

    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=EPOCHS)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.1)

    best_acc = 0.0
    print(f"\nTraining on: {DEVICE}")
    print("─" * 55)

    for epoch in range(1, EPOCHS + 1):
        model.train()
        train_loss, train_correct, train_total = 0.0, 0, 0
        for imgs, labels in tqdm(train_loader, desc=f"Epoch {epoch:02d}/{EPOCHS} [train]", leave=False):
            imgs, labels = imgs.to(DEVICE), labels.to(DEVICE)
            optimizer.zero_grad()
            out  = model(imgs)
            loss = criterion(out, labels)
            loss.backward()
            optimizer.step()
            train_loss    += loss.item() * imgs.size(0)
            train_correct += (out.argmax(1) == labels).sum().item()
            train_total   += imgs.size(0)

        model.eval()
        val_loss, val_correct, val_total = 0.0, 0, 0
        with torch.no_grad():
            for imgs, labels in val_loader:
                imgs, labels = imgs.to(DEVICE), labels.to(DEVICE)
                out       = model(imgs)
                val_loss += criterion(out, labels).item() * imgs.size(0)
                val_correct += (out.argmax(1) == labels).sum().item()
                val_total   += imgs.size(0)

        train_acc = 100 * train_correct / train_total
        val_acc   = 100 * val_correct   / val_total
        scheduler.step()

        print(f"Epoch {epoch:02d}/{EPOCHS}  "
              f"train_loss={train_loss/train_total:.4f}  train_acc={train_acc:.1f}%  "
              f"val_loss={val_loss/val_total:.4f}  val_acc={val_acc:.1f}%")

        if val_acc > best_acc:
            best_acc = val_acc
            torch.save({
                "model_state": model.state_dict(),
                "classes":     classes,
                "num_classes": num_classes,
            }, CHECKPOINT)
            print(f"  ✓ Best model saved (val_acc={best_acc:.1f}%)")

    print(f"\nTraining done! Best val accuracy: {best_acc:.1f}%")
    print(f"Model saved → {CHECKPOINT}")

# ── Fine-tune (resume from existing checkpoint) ───────────────────────────────

def fine_tune(data_dir: str, lr_override: float = None):
    """
    Existing best_model.pth se weights load karo aur new/additional dataset
    pe continue training karo. Same classes honi chahiye.

    - Checkpoint se weights + class list load hoti hai
    - Naya dataset ka class order checkpoint se match kiya jaata hai
    - LR default se kam rakha jaata hai (catastrophic forgetting avoid karne ke liye)
    - Best model phir se best_model.pth me overwrite hoga
    """
    if not Path(CHECKPOINT).exists():
        print(f"[Error] Checkpoint '{CHECKPOINT}' not found. Pehle --mode train chalao.")
        return

    convert_pdfs_to_jpg(data_dir)
    train_loader, val_loader, new_classes = load_datasets(data_dir)

    # ── Load existing checkpoint ────────────────────────────────────────────
    print(f"\nLoading checkpoint: {CHECKPOINT}")
    ckpt = torch.load(CHECKPOINT, map_location=DEVICE)
    old_classes = ckpt["classes"]

    # Class mismatch check
    old_set = set(old_classes)
    new_set = set(new_classes)
    missing = old_set - new_set
    extra   = new_set - old_set

    if extra:
        print(f"[Warning] New dataset me extra classes hain jo checkpoint me nahi: {extra}")
        print("          Ye classes training me ignore ho sakti hain — same classes rakho.")
    if missing:
        print(f"[Warning] Checkpoint ki ye classes new dataset me nahi hain: {missing}")
        print("          Unke liye data nahi milega — accuracy drop ho sakti hai.")

    # Class order: checkpoint ke order ko follow karo
    # (ImageFolder alphabetically sort karta hai, mismatch ho sakta hai)
    if old_classes != new_classes:
        print(f"\n[Info] Class order mismatch detected.")
        print(f"  Checkpoint order : {old_classes}")
        print(f"  Dataset order    : {new_classes}")
        print("  Checkpoint order use ho rahi hai.\n")

    num_classes = len(old_classes)
    model = build_model(num_classes)
    model.load_state_dict(ckpt["model_state"])
    print("Weights loaded from checkpoint ✓")

    # ── Optimizer — lower LR for fine-tuning ───────────────────────────────
    if lr_override is not None:
        head_lr     = lr_override
        backbone_lr = lr_override / 10
    else:
        head_lr     = LR / 5        # 2e-5  (fresh train ka 1/5)
        backbone_lr = LR_BACKBONE / 5  # 2e-6

    backbone_params = [p for n, p in model.named_parameters() if "classifier" not in n]
    head_params     = list(model.classifier.parameters())

    optimizer = torch.optim.AdamW([
        {"params": backbone_params, "lr": backbone_lr},
        {"params": head_params,     "lr": head_lr},
    ], weight_decay=1e-4)

    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=EPOCHS)
    criterion = nn.CrossEntropyLoss(label_smoothing=0.1)

    print(f"\nFine-tuning on  : {DEVICE}")
    print(f"Head LR         : {head_lr}")
    print(f"Backbone LR     : {backbone_lr}")
    print(f"Epochs          : {EPOCHS}")
    print("─" * 55)

    best_acc = 0.0

    for epoch in range(1, EPOCHS + 1):
        model.train()
        train_loss, train_correct, train_total = 0.0, 0, 0
        for imgs, labels in tqdm(train_loader, desc=f"Epoch {epoch:02d}/{EPOCHS} [finetune]", leave=False):
            imgs, labels = imgs.to(DEVICE), labels.to(DEVICE)
            optimizer.zero_grad()
            out  = model(imgs)
            loss = criterion(out, labels)
            loss.backward()
            optimizer.step()
            train_loss    += loss.item() * imgs.size(0)
            train_correct += (out.argmax(1) == labels).sum().item()
            train_total   += imgs.size(0)

        model.eval()
        val_loss, val_correct, val_total = 0.0, 0, 0
        with torch.no_grad():
            for imgs, labels in val_loader:
                imgs, labels = imgs.to(DEVICE), labels.to(DEVICE)
                out       = model(imgs)
                val_loss += criterion(out, labels).item() * imgs.size(0)
                val_correct += (out.argmax(1) == labels).sum().item()
                val_total   += imgs.size(0)

        train_acc = 100 * train_correct / train_total
        val_acc   = 100 * val_correct   / val_total
        scheduler.step()

        print(f"Epoch {epoch:02d}/{EPOCHS}  "
              f"train_loss={train_loss/train_total:.4f}  train_acc={train_acc:.1f}%  "
              f"val_loss={val_loss/val_total:.4f}  val_acc={val_acc:.1f}%")

        if val_acc > best_acc:
            best_acc = val_acc
            torch.save({
                "model_state": model.state_dict(),
                "classes":     old_classes,   # original class order preserve karo
                "num_classes": num_classes,
            }, CHECKPOINT)
            print(f"  ✓ Best model updated (val_acc={best_acc:.1f}%)")

    print(f"\nFine-tuning done! Best val accuracy: {best_acc:.1f}%")
    print(f"Model saved → {CHECKPOINT}")



def evaluate(data_dir: str):
    convert_pdfs_to_jpg(data_dir)
    ckpt    = torch.load(CHECKPOINT, map_location=DEVICE)
    classes = ckpt["classes"]
    model   = build_model(len(classes))
    model.load_state_dict(ckpt["model_state"])
    model.eval()

    ds     = datasets.ImageFolder(data_dir, transform=val_tf)
    loader = DataLoader(ds, batch_size=BATCH_SIZE, shuffle=False, num_workers=NUM_WORKERS)

    from sklearn.metrics import classification_report, confusion_matrix
    all_preds, all_labels = [], []

    with torch.no_grad():
        for imgs, labels in tqdm(loader, desc="Evaluating"):
            imgs  = imgs.to(DEVICE)
            preds = model(imgs).argmax(1).cpu().tolist()
            all_preds.extend(preds)
            all_labels.extend(labels.tolist())

    print("\nClassification Report:")
    print(classification_report(all_labels, all_preds, target_names=classes))
    print("Confusion Matrix:")
    print(confusion_matrix(all_labels, all_preds))

# ── Predict single image ──────────────────────────────────────────────────────

def _load_model_for_predict():
    ckpt    = torch.load(CHECKPOINT, map_location=DEVICE)
    classes = ckpt["classes"]
    model   = build_model(len(classes))
    model.load_state_dict(ckpt["model_state"])
    model.eval()
    return model, classes

def predict_image(image_path: str) -> tuple[str, float]:
    model, classes = _load_model_for_predict()
    img    = Image.open(image_path).convert("RGB")
    tensor = val_tf(img).unsqueeze(0).to(DEVICE)
    with torch.no_grad():
        logits = model(tensor)
        probs  = torch.softmax(logits, dim=1)[0]
        idx    = probs.argmax().item()
    label      = classes[idx]
    confidence = round(probs[idx].item() * 100, 1)
    print(f"{Path(image_path).name}  →  {label}  ({confidence}%)")
    return label, confidence

# ── Classify single file → copy to output dir ────────────────────────────────

def classify_file(
    file_path:  str,
    output_dir: str   = "./sorted_output",
    threshold:  float = 80.0,
) -> dict:
    """
    Ek single file (image ya PDF) lo, classify karo, aur output_dir me store karo.

    Output structure:
      output_dir/<label>/filename.jpg        (confidence >= threshold)
      output_dir/_low_confidence/filename    (confidence < threshold)

    Returns:
      {
        "file":       original file path,
        "label":      predicted class,
        "confidence": confidence % (float),
        "dest":       where file was copied,
        "status":     "ok" | "low_confidence" | "error",
      }
    """
    f = Path(file_path)

    if not f.exists():
        print(f"[Error] File not found: {file_path}")
        return {"file": file_path, "label": None, "confidence": 0,
                "dest": None, "status": "error"}

    model, classes = _load_model_for_predict()
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    try:
        # ── Load image ──────────────────────────────────────────────────────
        if f.suffix.lower() == ".pdf":
            if not FITZ_AVAILABLE:
                raise RuntimeError("PyMuPDF not installed — PDF support disabled. Run: pip install pymupdf")
            doc  = fitz.open(str(f))
            page = doc[0]
            pix  = page.get_pixmap(dpi=150)
            mode = "RGBA" if pix.alpha else "RGB"
            img  = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
            if pix.alpha:
                img = img.convert("RGB")
            doc.close()
        else:
            img = Image.open(f).convert("RGB")

        # ── Inference ───────────────────────────────────────────────────────
        tensor = val_tf(img).unsqueeze(0).to(DEVICE)
        with torch.no_grad():
            logits = model(tensor)
            probs  = torch.softmax(logits, dim=1)[0]
            idx    = probs.argmax().item()
            conf   = round(probs[idx].item() * 100, 1)

        label = classes[idx]

        # ── Copy to output folder ────────────────────────────────────────────
        if conf >= threshold:
            dest_folder = out_root / label
            status      = "ok"
        else:
            dest_folder = out_root / LOW_CONF_FOLDER
            status      = "low_confidence"

        _copy_to_output(f, dest_folder)
        dest_path = dest_folder / f.name

        print(f"\nFile      : {f.name}")
        print(f"Label     : {label}  ({conf}%)")
        print(f"Status    : {status}")
        print(f"Saved to  : {dest_path.resolve()}")

        return {
            "file":       str(f),
            "label":      label,
            "confidence": conf,
            "dest":       str(dest_path.resolve()),
            "status":     status,
        }

    except Exception as e:
        print(f"[Error] {f.name} → {e}")
        return {
            "file":       str(f),
            "label":      None,
            "confidence": 0,
            "dest":       None,
            "status":     f"error: {e}",
        }

# ── Image copy helper ─────────────────────────────────────────────────────────

def _copy_to_output(src: Path, dest_folder: Path):
    """
    src image ko dest_folder me copy karo.
    Agar same naam ki file already ho toh _1, _2 suffix lagao — overwrite nahi.
    """
    dest_folder.mkdir(parents=True, exist_ok=True)
    dest = dest_folder / src.name

    # Duplicate naam handle karo
    counter = 1
    while dest.exists():
        dest = dest_folder / f"{src.stem}_{counter}{src.suffix}"
        counter += 1

    shutil.copy2(src, dest)

# ── Predict folder -> sorted output + CSV ────────────────────────────────────

def predict_folder(
    input_dir:  str,
    output_dir: str  = "./sorted_output",
    output_csv: str  = "results.csv",
    threshold:  float = 80.0,          # confidence % — isse kam ho toh low_confidence folder
):
    """
    Har image ko classify karke:
      - output_dir/<label>/image.jpg    (confidence >= threshold)
      - output_dir/_low_confidence/image.jpg  (confidence < threshold)
    aur ek CSV results.csv bhi banega.

    --threshold 0  karo agar saari images label folder me chahiye (low_conf skip).
    """
    model, classes = _load_model_for_predict()

    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)

    exts  = {".jpg", ".jpeg", ".png", ".pdf"}
    files = [f for f in Path(input_dir).rglob("*") if f.suffix.lower() in exts]
    print(f"Found {len(files)} files in {input_dir}")
    print(f"Confidence threshold : {threshold}%")
    print(f"Output folder        : {out_root.resolve()}")
    print()

    rows = []

    for f in tqdm(files, desc="Predicting"):
        try:
            # ── Load image ──────────────────────────────────────────────────
            if f.suffix.lower() == ".pdf":
                if not FITZ_AVAILABLE:
                    raise RuntimeError("PyMuPDF not installed — cannot read PDFs")
                doc  = fitz.open(str(f))
                page = doc[0]
                pix  = page.get_pixmap(dpi=150)
                mode = "RGBA" if pix.alpha else "RGB"
                img  = Image.frombytes(mode, [pix.width, pix.height], pix.samples)
                if pix.alpha:
                    img = img.convert("RGB")
                doc.close()
            else:
                img = Image.open(f).convert("RGB")

            # ── Inference ───────────────────────────────────────────────────
            tensor = val_tf(img).unsqueeze(0).to(DEVICE)
            with torch.no_grad():
                logits = model(tensor)
                probs  = torch.softmax(logits, dim=1)[0]
                idx    = probs.argmax().item()
                conf   = round(probs[idx].item() * 100, 1)

            label = classes[idx]

            # ── Copy to output folder ────────────────────────────────────────
            if conf >= threshold:
                dest_folder = out_root / label          # e.g. sorted_output/invoice/
                copied_to   = "label_folder"
            else:
                dest_folder = out_root / LOW_CONF_FOLDER  # sorted_output/_low_confidence/
                copied_to   = "low_confidence"

            _copy_to_output(f, dest_folder)

            rows.append({
                "filename":       f.name,
                "source_path":    str(f),
                "format":         f.suffix.upper().lstrip("."),
                "classification": label,
                "confidence":     conf,
                "copied_to":      copied_to,   # label_folder ya low_confidence
                "size_kb":        round(f.stat().st_size / 1024, 1),
            })

        except Exception as e:
            rows.append({
                "filename":       f.name,
                "source_path":    str(f),
                "format":         f.suffix.upper().lstrip("."),
                "classification": f"Error: {e}",
                "confidence":     0,
                "copied_to":      "error",
                "size_kb":        0,
            })

    # ── Write CSV ────────────────────────────────────────────────────────────
    with open(output_csv, "w", newline="", encoding="utf-8") as fout:
        writer = csv.DictWriter(
            fout,
            fieldnames=["filename", "source_path", "format",
                        "classification", "confidence", "copied_to", "size_kb"]
        )
        writer.writeheader()
        writer.writerows(rows)

    # ── Summary ──────────────────────────────────────────────────────────────
    from collections import Counter
    total        = len(rows)
    placed       = sum(1 for r in rows if r["copied_to"] == "label_folder")
    low_conf     = sum(1 for r in rows if r["copied_to"] == "low_confidence")
    errors       = sum(1 for r in rows if r["copied_to"] == "error")

    print(f"\n{'─'*50}")
    print(f"Total files     : {total}")
    print(f"Placed (≥{threshold}%) : {placed}")
    print(f"Low confidence  : {low_conf}  →  {out_root / LOW_CONF_FOLDER}")
    print(f"Errors          : {errors}")
    print(f"CSV saved       : {output_csv}")
    print(f"{'─'*50}")

    label_counts = Counter(
        r["classification"] for r in rows if r["copied_to"] == "label_folder"
    )
    print("\nLabel-wise count (placed only):")
    for cls, cnt in sorted(label_counts.items(), key=lambda x: -x[1]):
        print(f"  {cls:<35} {cnt}")

# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    multiprocessing.freeze_support()

    parser = argparse.ArgumentParser(description="Document Image Classifier")
    parser.add_argument("--mode", choices=["train", "finetune", "eval", "predict", "predict_folder", "classify_file"],
                        required=True)
    parser.add_argument("--data_dir",   default="./data",
                        help="Folder with class subfolders (train/eval)")
    parser.add_argument("--image",      default=None,
                        help="Single image path (predict mode)")
    parser.add_argument("--input_dir",  default="./new_files",
                        help="Folder to classify (predict_folder mode)")
    parser.add_argument("--output_dir", default="./sorted_output",
                        help="Destination root for sorted images (predict_folder mode)")
    parser.add_argument("--output_csv", default="results.csv",
                        help="Output CSV path (predict_folder mode)")
    parser.add_argument("--threshold",  type=float, default=80.0,
                        help="Confidence %% threshold (default 80). "
                             "Below this → _low_confidence folder. "
                             "Set 0 to disable.")
    parser.add_argument("--epochs",     type=int,   default=EPOCHS)
    parser.add_argument("--batch_size", type=int,   default=BATCH_SIZE)
    parser.add_argument("--lr",         type=float, default=None,
                        help="Learning rate override for finetune mode (default: uses LR/LR_BACKBONE from config)")
    args = parser.parse_args()

    EPOCHS     = args.epochs
    BATCH_SIZE = args.batch_size

    if args.mode == "train":
        train(args.data_dir)
    elif args.mode == "finetune":
        fine_tune(args.data_dir, lr_override=args.lr)
    elif args.mode == "eval":
        evaluate(args.data_dir)
    elif args.mode == "predict":
        if not args.image:
            print("Error: --image path required for predict mode")
        else:
            predict_image(args.image)
    elif args.mode == "predict_folder":
        predict_folder(
            input_dir  = args.input_dir,
            output_dir = args.output_dir,
            output_csv = args.output_csv,
            threshold  = args.threshold,
        )
    elif args.mode == "classify_file":
        if not args.image:
            print("Error: --image <file_path> required for classify_file mode")
        else:
            classify_file(
                file_path  = args.image,
                output_dir = args.output_dir,
                threshold  = args.threshold,
            )