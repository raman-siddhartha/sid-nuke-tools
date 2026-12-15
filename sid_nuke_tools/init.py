# Sid Nuke Tools: puts each tool folder on Nuke's plugin path so its modules can be imported.
# Nuke runs this file when the folder is added with nuke.pluginAddPath (see the README).
import os

import nuke

_HERE = os.path.dirname(os.path.abspath(__file__))
for _folder in ("match", "edge", "lens_flare", "connect", "focus", "lens_aberrations"):
    nuke.pluginAddPath(os.path.join(_HERE, _folder))

# Connect: stop a render when a Connect node has no source (also on the farm).
try:
    import connect_node  # noqa: E402
    connect_node.install_render_check()
except ImportError:
    pass
