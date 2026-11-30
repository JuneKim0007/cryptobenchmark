from pathlib import Path

# worker.py is a script the orchestrator starts as its pipeline.py; importing it would run it
WORKER = Path(__file__).with_name("worker.py")
