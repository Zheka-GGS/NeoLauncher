import os, shutil, subprocess, sys, tempfile
sys.path.insert(0, ".")
os.environ["PATH"] = os.pathsep.join(
    p for p in os.environ["PATH"].split(os.pathsep) if not os.path.isfile(os.path.join(p, "java.exe")))
os.environ.pop("JAVA_HOME", None)
assert shutil.which("java") is None
import launcher_core
import launcher_import
root = tempfile.mkdtemp()
for version, loader in (("1.20.1", "Forge"), ("1.20.1", "Fabric"), ("1.21.1", "NeoForge")):
    installed = launcher_core.install_profile(version, loader, root)
    java = launcher_core.resolve_java(root, installed)
    command = launcher_core.build_command(installed, root, "Tester", 2, java_path=java)
    print("VERIFY OK", loader, installed, "java:", java.split("runtime")[-1], "args:", len(command))
print("VERIFY FOUND", [(f.name, f.game_version, f.loader, f.build) for f in launcher_import.scan_minecraft(__import__("pathlib").Path(root))])
