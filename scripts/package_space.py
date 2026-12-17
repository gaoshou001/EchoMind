"""Export an allowlisted source-only zip; never include .env, history or data."""
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parent.parent
FILES = ["app.py", "requirements.txt", "SPACE_README.md", "HF_SPACES_DEPLOYMENT.md", ".gitignore",
         ".env.spaces.example", "agents/agent_orchestrator.py", "agents/tools.py",
         "core/intent_recognizer.py", "core/llm_utils.py", "core/performance.py", "core/skill_loader.py",
         "spaces_demo/__init__.py", "spaces_demo/engine.py", "spaces_demo/retrieval.py",
         "tests/test_spaces_demo.py", "scripts/check_spaces.py"]


def main():
    paths = [ROOT / name for name in FILES]
    paths += sorted((ROOT / "demo_knowledge").glob("*.md"))
    paths += sorted((ROOT / "skills").glob("*/SKILL.md"))
    destination = ROOT / "dist" / "echomind-space.zip"
    destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in paths:
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(ROOT):
                raise ValueError(f"Missing or invalid deployment source: {path.name}")
            arcname = "README.md" if path.name == "SPACE_README.md" else str(path.relative_to(ROOT))
            archive.write(path, arcname.replace("\\", "/"))
    print(f"Created {destination.name}: {len(paths)} source files, {destination.stat().st_size} bytes")


if __name__ == "__main__":
    main()
