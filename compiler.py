import subprocess

from lib.uid import uid
from lib.utils.folder_manager import FolderManager

# clear old build output
FolderManager.clear_folder("./dist")

# build .exe
buildCmd = f"pyinstaller ./main.py --name {uid} --onefile --noconsole --icon ./avatar/kleber-icon.ico --add-data \"./avatar/kleber-icon.ico;avatar\" --add-data \"./avatar/kleber-icon-256.png;avatar\""
subprocess.run(["powershell", "-Command", buildCmd])

# clear build files
FolderManager.clear_folder("./build")
FolderManager.delete_file(f"./{uid}.spec")
