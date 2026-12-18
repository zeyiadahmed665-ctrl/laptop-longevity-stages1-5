import os, backup, history
def test_data_dir_not_temp():
    assert "_MEIPASS" not in history.data_dir()
def test_backup_verify(tmp_path):
    (tmp_path/"x.txt").write_text("ok")
    assert backup.verify_backup(str(tmp_path))
