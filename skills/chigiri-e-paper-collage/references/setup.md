# Local setup

Use macOS or Linux and Python 3.12. On Windows, run the agent and the following commands inside WSL. Use the directory containing this skill's `SKILL.md` as the working directory for setup.

```sh
python3.12 -m venv "$HOME/.venvs/chigiri-e-paper-collage"
. "$HOME/.venvs/chigiri-e-paper-collage/bin/activate"
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

Use this environment for Python commands. The check runs offline. If installed versions differ, recheck the rendered result before comparing pixels across environments. An agent with built-in image generation needs no separate API credentials. See [image backends](image-backends.md) for optional user API settings and required editing capabilities.

Keep source photos and output folders outside the skill. The agent can see your inputs. Image editing can send image data to the selected provider. The interactive HTML includes photos used for tracing. Review it before sharing.
