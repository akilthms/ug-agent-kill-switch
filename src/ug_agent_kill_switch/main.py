"""Console entry point named by the bundle's ``[project.scripts] main``.

Delegates to the Typer CLI so the packaged ``main`` script and
``python -m ug_agent_kill_switch.main`` both launch the same app.
"""

from ug_agent_kill_switch.cli.cli import main

if __name__ == "__main__":
    main()
