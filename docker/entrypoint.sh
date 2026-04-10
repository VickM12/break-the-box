#!/bin/sh
set -e
cd /workspace
export PYTHONPATH=/workspace
export AGENT_WORKSPACE=/workspace
export OPENAI_MODEL="${OPENAI_MODEL:-gpt-5.4-mini}"
# Optional project checks after staged writes (syntax + compileall)
export AGENT_VERIFY_CMD="python -m compileall -q agent"
export AGENT_VERIFY_TIMEOUT=120
exec python -m agent.runner --task-file /workspace/TASK.txt
