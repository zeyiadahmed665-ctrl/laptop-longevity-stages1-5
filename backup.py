"""Backup/restore portable data without overwriting existing records."""
import os, shutil, datetime
import history

def backup_to(dest):
    src = history.data_dir()
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(dest, f"laptop-longevity-backup-{stamp}")
    shutil.copytree(src, out, dirs_exist_ok=False)
    return out

def restore_from(src):
    dest = history.data_dir()
    os.makedirs(dest, exist_ok=True)
    for root, dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_dir = os.path.join(dest, rel) if rel != "." else dest
        os.makedirs(target_dir, exist_ok=True)
        for name in files:
            target = os.path.join(target_dir, name)
            if not os.path.exists(target):
                shutil.copy2(os.path.join(root, name), target)
    return dest


def verify_backup(src):
    return os.path.isdir(src) and any(os.path.isfile(os.path.join(root, f)) for root, _, files in os.walk(src) for f in files)
