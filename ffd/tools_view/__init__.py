"""FFOracle's command-line tools inside the workbench.

* ``catalog`` — every runnable tool, grouped, with its requirements (new ``tools/*.py`` are
  discovered); ``introspect`` reads a tool's argparse options in a child process;
  ``forms`` turns them into form fields and the values back into an argv; ``deps`` checks
  requirements and builds the pip command; ``runner`` runs a tool in the background and
  streams its output; ``settings`` holds the user's file paths (toolkit config, never
  committed); ``checks`` reads a packed OBB back and summarises a bake.
* Views: ``tab.ToolRunnerTab`` (Tools > Tool Runner), ``pipeline_tabs`` (FFSmith Bake,
  OBB Pack / Extract) and ``analysis_tabs`` (Boot Data TOC, Job Learn Tables, BSC Checks,
  Battle Census).
"""
