# Connect node v5 for Nuke 17.
# Save as connect_node.py in your ~/.nuke folder and add the menu lines to menu.py.
# Or paste into the Script Editor to open the Connect popup.
import colorsys
import random
import re
import textwrap
import uuid

import nuke

# Live label on the node in the DAG. A node with no input shows NOT CONNECTED in bold. It is a plain
# label expression, so it stays right with no callback, in a loaded script or a pasted one.
LABEL = ("[if {[catch {value input0.name} r]} {set r \"<b>NOT CONNECTED</b>\"} "
         "else {set r \"Connected to $r\"}; set r]")

CONNECT_COLOR = 0x1fb8c800   # teal, connected
DUMMY_COLOR = 0xf0901800     # orange, connected dummy
CHILD_COLOR = 0x8a4fd000     # purple, child Connect (wired to another Connect)
BROKEN_COLOR = 0xFF000000    # red, not connected
LABEL_SIZE = 20
CLASS_TINT = 0.35            # share of the source class colour mixed into the role colour
TIDY_GAP = 20                # least space left between tidied nodes, in graph units

# Walks Connect and dummy nodes to the real source. Returns (text, ok).
# ok is False when nothing is connected or a dummy in the chain leads nowhere.
# Kept as one self-contained function so it also works inside node callbacks.
DESCRIBE = """
def live(node):
    # The node, or None when it is None or has been deleted. Nuke can keep reporting a deleted node
    # (as an input, from toNode, in allNodes) and touching it raises ValueError or RuntimeError.
    if node is None:
        return None
    try:
        node.fullName()
    except (ValueError, RuntimeError):
        return None
    return node


def up_of(node):
    # The node wired to input 0, or None (a deleted one counts as no input).
    return live(node.input(0))


def parent_gap(node):
    # What is wrong with a child's wire, or '' when it is right (or the node is not a child). A child must
    # be wired to the parent or dummy that has its UUID: nothing, another node, or a parent of another
    # script (a node pasted from another script finds no parent here) leaves it broken.
    if 'connectRole' not in node.knobs() or node['connectRole'].value() != 'child':
        return ''
    up = up_of(node)
    if up is None:
        return 'Parent not found (not connected)'
    if 'connectUUID' not in up.knobs() or up['connectUUID'].value() != node['connectUUID'].value():
        return 'Parent not found (wired to ' + up.name() + ')'
    return ''


def describe(node):
    gap = parent_gap(node)
    if gap:
        return gap, False
    via = []
    src = up_of(node)
    while src is not None and 'connectNode' in src.knobs():
        nxt = up_of(src)
        if nxt is None or len(via) >= 20:
            return 'Nothing (' + src.name() + ' is not connected)', False
        via.append(src.name())
        src = nxt
    if src is None:
        return 'Nothing', False
    if via:
        return src.name() + ' (via ' + ' > '.join(via) + ')', True
    return src.name(), True
"""

# What a Connect node does when something changes. It runs inside the node, so a pasted, loaded
# or imported node behaves the same with no module callback and no timing. The target is kept in
# saved knobs (connectNode = its name, connectUUID, connectRole) and the node re-wires itself from
# them on every change, which includes the knobs being restored by a paste.
#   parent / dummy: wired to the node named in connectNode (the real source, or a dummy). A wire
#          put on it afterwards to a node with the same name apart from its number (a paste that
#          copied the source along and renamed Read21 to Read22) is kept and the name follows it.
#          Any other wire to a node other than the named one is put back on the named node.
#          When the named node does not exist, the wire is never cut: the name follows the wire.
#   child: wired to the parent that has its UUID. A wire to a parent (or dummy) is taken as it
#          is and the child adopts that UUID; any other wire (nothing, another child, a real node:
#          what a paste does) is put right by name, then by UUID. The whole-graph search for the
#          UUID runs only on events that can change the answer (not on every redraw or edit).
#   a parent that arrives with a UUID another parent already has (a copy pasted in the same graph)
#   becomes another child of that parent; a parent that arrives takes the children that were
#   waiting for its UUID. connect_node.settle_parent does both, once per node, from whichever
#   callback event comes first after the node is complete (not tied to one particular knob).
# While a paste is still restoring the node's knobs (the identity knobs do not exist yet) it does
# nothing; the last restored knob gives it its turn.
# Dragging or selecting the node does nothing. The display and the tint come from connect_node.py;
# without the module the node keeps its wire only.
# A pasted or loaded node is wired by its first UI update (UPDATE below), because Nuke does not
# always call knobChanged for the knobs a paste restores. UPDATE runs once per copy of the node: the
# connectChecked marker, never saved, is set when it is done, and after that UPDATE is a one-line test.
RESOLVE = """
role = n['connectRole'].value()
uid = n['connectUUID'].value()
name = n['connectNode'].value()
me = n.fullName()


def parent_type(x):
    x = live(x)
    return x is not None and x.fullName() != me and 'connectUUID' in x.knobs() \\
        and x['connectRole'].value() != 'child'


cur = up_of(n)
if role == 'child':
    target = None
    if parent_type(cur):
        target = cur
        if uid != cur['connectUUID'].value():
            n['connectUUID'].setValue(cur['connectUUID'].value())
    else:
        p = live(nuke.toNode(name)) if name else None
        if parent_type(p) and p['connectUUID'].value() == uid:
            target = p
        elif uid and k in ('', 'inputChange', 'connectNode', 'connectUUID', 'connectRole'):
            try:
                import connect_node
                found = [x for x in connect_node.connects_with_uuid(n, uid) if parent_type(x)]
            except ImportError:
                found = []
            target = found[0] if found else None
    if target is not None and (cur is None or cur.fullName() != target.fullName()):
        n.setInput(0, target)
    if target is not None and name != target.name():
        n['connectNode'].setValue(target.name())
else:
    target = live(nuke.toNode(name)) if name else None
    if k == 'inputChange' and cur is not None and cur.fullName() != me \
            and cur.name().rstrip('0123456789') == name.rstrip('0123456789'):
        target = cur
        if name != cur.name():
            n['connectNode'].setValue(cur.name())
    if target is not None and target.fullName() == me:
        target = None
    if target is not None:
        if cur is None or cur.fullName() != target.fullName():
            n.setInput(0, target)
    elif cur is not None and name != cur.name():
        # The saved name matches no node (the source was renamed, or the node was pasted or loaded
        # where that name does not exist). A wire that is there is never cut: the name follows it.
        n['connectNode'].setValue(cur.name())
"""

# Typing in the Name field renames the whole group (the parent and all its children).
RENAME = """
if k == 'connectRename':
    try:
        import connect_node
        connect_node.rename_group(n)
    except ImportError:
        pass
    except Exception:
        import traceback
        traceback.print_exc()
"""

# A pasted parent that is a copy becomes a child; a parent that arrives takes its waiting children.
# Errors are printed to the Script Editor, not swallowed.
SETTLE = """
try:
    import connect_node
    connect_node.settle_parent(n)
except ImportError:
    pass
except Exception:
    import traceback
    traceback.print_exc()
"""

# The display (info line, tile colour, remembered source) is connect_node.refresh_display. When this
# node's wire or target changes, the Connect nodes wired below it are refreshed too: that is what
# keeps them current, so nothing has to poll.
DISPLAY = """
try:
    import connect_node
    connect_node.refresh_display(n, OK_COLOR)
    if k in ('inputChange', 'connectNode'):
        connect_node.refresh_below(n)
except ImportError:
    pass
except Exception:
    import traceback
    traceback.print_exc()
"""

CALLBACK = DESCRIBE + """
n = nuke.thisNode()
try:
    k = nuke.thisKnob().name()
except Exception:
    k = ''
have = n.knobs()
if k not in ('xpos', 'ypos', 'selected') and 'connectRole' in have and 'connectUUID' in have:
""" + textwrap.indent(RENAME + RESOLVE + SETTLE + DISPLAY, '    ')

# updateUI. It runs on nearly every UI event for every Connect node, so it must cost almost nothing:
# one knob read, and the real work (connect_node.on_update) only until the node has been settled.
UPDATE = """
try:
    done = nuke.thisNode()['connectChecked'].value()
except (NameError, KeyError):
    done = ''
if not done:
    try:
        import connect_node
        connect_node.on_update()
    except ImportError:
        pass
"""

# onCreate: a pasted or loaded node is wired as soon as it exists (see connect_node.after_create).
CREATE = """
try:
    import connect_node
    connect_node.after_create(nuke.thisNode())
except ImportError:
    pass
except Exception:
    import traceback
    traceback.print_exc()
"""

PICK_SELECTED = """
n = nuke.thisNode()
sel = [x for x in nuke.selectedNodes() if x.fullName() != n.fullName()]
if len(sel) == 1:
    try:
        import connect_node
        connect_node.point_at(n, sel[0])
    except ImportError:
        n['connectNode'].setValue(sel[0].name())
        n.setInput(0, sel[0])
else:
    nuke.message('Select exactly one node (not this Connect node), then click again.')
"""

def module_call(call):
    # Button code that calls a function in connect_node.py, with a friendly message if it is missing.
    return ("try:\n    import connect_node\nexcept ImportError:\n"
            "    nuke.message('This needs connect_node.py in your .nuke folder.')\n"
            "else:\n    connect_node." + call + "\n")


# List, find-broken and the favourites buttons live in connect_node.py.
LIST_ALL = module_call('list_all()')
PICK_FAVOURITE = module_call('pick_favourite()')
CREATE_CHILD = module_call('create_child()')
ADD_FAVOURITE = module_call('add_favourite()')

GO_TO_PARENT = module_call('go_to_parent(nuke.thisNode())')
OPEN_SOURCE = module_call('open_source_of(nuke.thisNode())')
SELECT_USERS = module_call('select_users(nuke.thisNode())')

# The command of every button on a Connect node, by knob name.
BUTTON_CODE = {'pickSelected': PICK_SELECTED, 'pickFavourite': PICK_FAVOURITE, 'goToParent': GO_TO_PARENT,
               'openSource': OPEN_SOURCE, 'createChild': CREATE_CHILD, 'addFavourite': ADD_FAVOURITE,
               'listAll': LIST_ALL, 'selectUsers': SELECT_USERS}

exec(DESCRIBE)


def undoable(name):
    # One undo step for a whole action. The Ctrl+Tab popup and the panels call these from Qt, outside
    # a Nuke command, so without a group every node, knob and wire change is its own undo step and
    # Ctrl+Z only peels off the last one (leaving a bare NoOp). Groups nest, so an action that
    # calls another stays one step.
    def wrap(func):
        def run(*args, **kwargs):
            nuke.Undo.begin(name)
            try:
                return func(*args, **kwargs)
            except Exception:
                nuke.Undo.cancel()
                raise
            finally:
                nuke.Undo.end()
        run.__name__ = func.__name__
        run.__doc__ = func.__doc__
        return run
    return wrap


def all_connects(group=None):
    # The Connect nodes of one graph level: the root, or the Group that holds a given node.
    nodes = nuke.allNodes(group=group) if group is not None else nuke.allNodes()
    return [x for x in nodes if live(x) is not None and 'connectNode' in x.knobs()]


def group_of(node):
    # The Group (or root) that holds node, so a Connect inside a Group looks only inside it.
    try:
        return node.parent()
    except (AttributeError, RuntimeError):
        return None


def is_dummy(node):
    return 'isDummy' in node.knobs() and bool(node['isDummy'].value())


def jump(target):
    # Selects only the target and centres on it. Select all, then invert, clears the selection without
    # touching the nodes one by one.
    nuke.selectAll()
    nuke.invertSelection()
    target.setSelected(True)
    nuke.zoom(nuke.zoom(), [target.xpos() + target.screenWidth() / 2, target.ypos() + target.screenHeight() / 2])


def uuid_of(node):
    return node['connectUUID'].value() if 'connectUUID' in node.knobs() else ''


def is_child_node(node):
    # A child is a Connect that follows a parent or dummy. Nodes made before the shared UUID
    # only carry the old parent knobs, which still mark them as children until they migrate.
    if 'connectRole' in node.knobs() and node['connectRole'].value() == 'child':
        return True
    for knob in ('connectParentUUID', 'connectParent'):
        if knob in node.knobs() and node[knob].value():
            return True
    return False


def ensure_ids(node, child=None):
    # Gives a Connect node its UUID and role knobs (older nodes lack them) and a UUID.
    # A parent or dummy owns a UUID; its children share it. Returns the UUID.
    for name, label in (('connectChecked', 'Checked'), ('connectSource', 'Source'), ('connectUUID', 'UUID'),
                        ('connectRole', 'Role')):
        if name not in node.knobs():
            knob = nuke.String_Knob(name, label)
            knob.setFlag(nuke.INVISIBLE)
            if name == 'connectChecked':
                # Never written to a script, so every pasted or loaded node starts without it.
                knob.setFlag(nuke.DO_NOT_WRITE)
            node.addKnob(knob)
    if not node['connectUUID'].value():
        node['connectUUID'].setValue(uuid.uuid4().hex)
    if child is not None:
        node['connectRole'].setValue('child' if child else 'parent')
    return node['connectUUID'].value()


def find_parent(wanted, skip=None):
    # The parent or dummy (a Connect that is not a child) with that UUID, or None.
    if not wanted:
        return None
    for x in all_connects(group_of(skip) if skip is not None else None):
        if uuid_of(x) == wanted and not is_child_node(x) and (skip is None or x.fullName() != skip.fullName()):
            return x
    return None


def _blend(base, other, amount):
    out = 0
    for shift in (24, 16, 8):
        a, b = (base >> shift) & 255, (other >> shift) & 255
        out |= int(round(a * (1 - amount) + b * amount)) << shift
    return out


def tint_color(node, base):
    # Role colour with a share of the real source's class colour. The role stays readable.
    src = real_source(node)
    if src is None:
        return base
    own = src['tile_color'].value() & 0xffffff00
    return _blend(base, own or nuke.defaultNodeColor(src.Class()) & 0xffffff00, CLASS_TINT)


def title_for(base, role):
    # The node's name and title. The naming scheme lives only here.
    return '%s_%s' % (base, role)


def node_label(is_dot, dummy=False):
    # The live label on the node. A Dot has no name line, so its title goes into the label.
    label = LABEL.replace('Connected to', 'Dummy to') if dummy else LABEL
    return '[value connectTitle]\n' + label if is_dot else label


BROKEN_LABEL = '<b>PARENT NOT FOUND</b>'


def broken_label(is_dot):
    return '[value connectTitle]\n' + BROKEN_LABEL if is_dot else BROKEN_LABEL


def title_of(node):
    return node['connectTitle'].value() if 'connectTitle' in node.knobs() and node['connectTitle'].value() \
        else node.name()


def _natural(text):
    # Sort key that reads trailing numbers as numbers: plate_child, plate_child1, plate_child2, plate_child10.
    return [int(part) if part.isdigit() else part for part in re.findall(r'\d+|\D+', text.lower())]


def connect_groups():
    # One pass over the Connect nodes. Returns ([(parent, [children])], [orphans]), groups sorted
    # by title. A child belongs to the parent or dummy that has its UUID, whatever it is wired to;
    # a child whose parent is not in the script is an orphan.
    nodes = all_connects()
    by_uuid = {}
    groups = {}
    for x in nodes:
        if not is_child_node(x):
            groups[x.fullName()] = (x, [])
            by_uuid.setdefault(uuid_of(x), x)
    orphans = []
    for x in nodes:
        if is_child_node(x):
            parent = by_uuid.get(uuid_of(x)) if uuid_of(x) else None
            (groups[parent.fullName()][1] if parent is not None else orphans).append(x)
    ordered = sorted(groups.values(), key=lambda g: title_of(g[0]).lower())
    for _parent, kids in ordered:
        kids.sort(key=lambda k: (title_of(k).lower(), _natural(k.name())))
    return ordered, orphans


def group_rows(groups):
    # The Ctrl+Tab list: one row per parent or dummy, however many children it has, because picking
    # any of them does the same thing (adds one more child). Returns (search text, parent's full
    # name, label, kind) for each; typing a child's name still finds its group.
    rows = []
    for parent, kids in groups:
        up = up_of(parent)
        kind = 'dummy' if is_dummy(parent) else 'parent'
        label = '%s   (%d child%s, from %s)' % (title_of(parent), len(kids), '' if len(kids) == 1 else 'ren',
                                                  up.name() if up is not None else 'nothing')
        search = ' '.join([title_of(parent)] + [title_of(k) for k in kids]).lower()
        rows.append((search, parent.fullName(), label, kind))
    return rows


def status_of(node, parent=None):
    # (ok, text) for the list panel. parent is the node a child's UUID points at (None if missing).
    if is_child_node(node):
        if parent is None:
            return False, 'no parent with this UUID in the script'
        up = up_of(node)
        if up is None:
            return False, 'not connected (its parent is %s)' % parent.name()
        if up.fullName() != parent.fullName():
            return False, 'wired to %s, not to its parent %s' % (up.name(), parent.name())
    info, ok = describe(node)
    return ok, info


def _rewire(child, parent):
    child['connectNode'].setValue(parent.name())
    child.setInput(0, parent)
    return up_of(child) is not None and up_of(child).fullName() == parent.fullName()


def role_color(node, fallback):
    # The tile colour of the node's role, read from the node so a re-pointed child keeps it right.
    if is_dummy(node):
        return DUMMY_COLOR
    if is_child_node(node):
        return CHILD_COLOR
    return CONNECT_COLOR if 'connectRole' in node.knobs() else fallback


@undoable('Point Connect node')
def point_at(node, target):
    # Pick Selected Node / Pick Favourite. A child pointed at a real node no longer follows a
    # parent: it becomes a parent of its own with a new UUID (set first, so the callback sees the
    # final state). Pointed at a parent or dummy it just follows that one.
    if is_child_node(node) and 'connectNode' not in target.knobs():
        # Role and UUID change together, so the node's own callback is switched off meanwhile: it
        # would otherwise see a parent with the old UUID and turn the node back into a child.
        callback = node['knobChanged'].value()
        node['knobChanged'].setValue('')
        try:
            ensure_ids(node, child=False)
            node['connectUUID'].setValue(uuid.uuid4().hex)
            node['hide_input'].setValue(False)
        finally:
            node['knobChanged'].setValue(callback)
    node['connectNode'].setValue(target.name())
    node.setInput(0, target)


def demote(node, parent):
    # A copy of a parent (or dummy) pasted in the same graph is another child of it, not a second
    # parent with the same name: it takes a child's role, name, title and label, loses the buttons
    # only a parent has, and is wired to the original.
    title = title_for(base_of(parent), 'child')
    ensure_ids(node, child=True)
    if 'isDummy' in node.knobs():
        node['isDummy'].setValue(False)
    if 'connectTitle' in node.knobs():
        node['connectTitle'].setValue(title)
    for name in ('createChild', 'selectUsers'):
        if name in node.knobs():
            node.removeKnob(node[name])
    node['label'].setValue(node_label(node.Class() == 'Dot'))
    node['hide_input'].setValue(True)
    node.setName(free_name(title))
    _rewire(node, parent)


def settle_parent(node):
    # Runs from a parent's own callbacks, once per copy of the node (the connectChecked marker is
    # never saved, so a pasted or loaded node starts without it) and only when the node is complete.
    # If another parent already has this UUID, this node is a copy pasted in the same graph and
    # becomes another child of it. Otherwise it takes the children that were waiting for its UUID.
    have = node.knobs()
    if 'connectRole' not in have or 'connectUUID' not in have:
        return
    if node['connectRole'].value() != 'parent' or not node['connectUUID'].value():
        return
    ensure_ids(node)    # a paste that dropped the marker knob gets it back here
    if node['connectChecked'].value():
        return
    node['connectChecked'].setValue('1')
    mine = node['connectUUID'].value()
    owners, waiting = [], []
    for x in connects_with_uuid(node, mine):
        if x.fullName() == node.fullName():
            continue
        if not is_child_node(x):
            owners.append(x)
        elif up_of(x) is None:
            waiting.append(x)
    if owners:
        demote(node, owners[0])
        return
    for x in waiting:
        _rewire(x, node)


def selected_source():
    # The node to use as the source of a rebuilt parent: the one real node selected, if any.
    sel = nuke.selectedNodes()
    return sel[0] if len(sel) == 1 and 'connectNode' not in sel[0].knobs() else None


def original_source(kids):
    # The real node the lost parent was wired to. Its children remember it (connectSource).
    for kid in kids:
        if 'connectSource' in kid.knobs() and kid['connectSource'].value():
            src = nuke.toNode(kid['connectSource'].value())
            if src is not None and 'connectNode' not in src.knobs():
                return src
    return None


@undoable('Rebuild Connect parent')
def rebuild_parent(kids, source=None):
    # The parent of these children (they share one UUID) is gone. Makes a new parent that takes
    # that UUID and wires every child to it. It gets the source when one is given, else it waits
    # for one (Pick Selected Node on it).
    first = kids[0]
    parent = make_node(base=base_of(first), pos=(first.xpos(), first.ypos() - 80))
    if parent is None:
        return None
    ensure_ids(parent, child=False)
    parent['connectUUID'].setValue(uuid_of(first))
    if source is not None:
        parent['connectNode'].setValue(source.name())
        parent.setInput(0, source)
    for kid in kids:
        _rewire(kid, parent)
    return parent


def _rebuilt_text(parent, count, source):
    where = 'wired to %s' % source.name() if source is not None else \
        'no source yet: select the source and use Pick Selected Node on it'
    return '%d child node(s) wired to the new parent %s (%s).' % (count, parent.name(), where)


@undoable('Repair Connect')
def repair(node, parent):
    # Wires a child back to the parent that has its UUID. When that parent is gone, makes a new
    # one and wires every child that shared the UUID to it. Returns (fixed, message).
    if not is_child_node(node):
        return False, '%s is a parent: it has no children to repair. Give it a source with Pick Selected Node.' \
            % node.name()
    if parent is None:
        _groups, orphans = connect_groups()
        kids = [k for k in orphans if uuid_of(k) == uuid_of(node)] or [node]
        source = original_source(kids) or selected_source()
        parent = rebuild_parent(kids, source)
        if parent is None:
            return False, '%s: could not create a new parent.' % node.name()
        return True, _rebuilt_text(parent, len(kids), source)
    if not _rewire(node, parent):
        return False, '%s: Nuke refused the wire (a loop?).' % node.name()
    return True, '%s wired to %s.' % (node.name(), parent.name())


@undoable('Repair all broken Connect nodes')
def repair_all_broken():
    # Repairs every child that is not wired to its parent. Children whose parent is gone get a new
    # parent (one per lost UUID). A parent without a source cannot be fixed here and is reported.
    groups, orphans = connect_groups()
    fixed, problems = [], []
    for parent, kids in groups:
        if up_of(parent) is None:
            problems.append('%s has no source (give it one with Pick Selected Node).' % parent.name())
        for kid in kids:
            if status_of(kid, parent)[0]:
                continue
            ok, text = repair(kid, parent)
            (fixed if ok else problems).append(text)
    lost = {}
    for kid in orphans:
        lost.setdefault(uuid_of(kid), []).append(kid)
    selected = selected_source()
    for kids in lost.values():
        source = original_source(kids) or selected
        parent = rebuild_parent(kids, source)
        if parent is None:
            problems.append('%s: could not create a new parent.' % kids[0].name())
        else:
            fixed.append(_rebuilt_text(parent, len(kids), source))
            if source is None:
                problems.append('%s has no source (give it one with Pick Selected Node).' % parent.name())
    if not fixed and not problems:
        nuke.message('No broken Connect nodes.')
        return
    nuke.message('Repaired %d problem(s).\n%s%s%s' % (
        len(fixed), '\n'.join(fixed), '\n\nStill needs you:\n' if problems else '', '\n'.join(problems)))


def _is_graph(widget):
    # The Node Graph is the widget of class (or object name) DAG.
    return widget.metaObject().className() == 'DAG' or widget.objectName() == 'DAG'


def _to_graph(widget, local):
    # A pixel inside the Node Graph widget -> graph coordinates, for the view as it is now.
    cx, cy = nuke.center()
    zoom = nuke.zoom()
    return (cx + (local.x() - widget.width() / 2.0) / zoom, cy + (local.y() - widget.height() / 2.0) / zoom)


def cursor_graph_pos(quiet=False):
    # Where the mouse is in the Node Graph, in graph coordinates, or None when no Node Graph is
    # found under the cursor. The graph widget is looked for three ways (the widget under the
    # cursor and its parents, then every visible widget that contains the cursor, then by object
    # name); if all fail the widgets seen are printed to the Script Editor so the cause is visible.
    try:
        from PySide6 import QtWidgets, QtGui
    except ImportError:
        from PySide2 import QtWidgets, QtGui
    pos = QtGui.QCursor.pos()
    chain = []
    w = QtWidgets.QApplication.widgetAt(pos)
    found = None
    while w is not None and found is None:
        chain.append('%s(%s)' % (w.metaObject().className(), w.objectName()))
        found = w if _is_graph(w) else None
        w = w.parentWidget()
    if found is None:
        for w in QtWidgets.QApplication.allWidgets():
            if w.isVisible() and _is_graph(w) and w.rect().contains(w.mapFromGlobal(pos)):
                found = w
                break
    if found is None:
        if not quiet:
            print('Connect: no Node Graph found under the cursor, placing next to the parent. '
                  'Widgets under the cursor: ' + ' > '.join(chain))
        return None
    return _to_graph(found, found.mapFromGlobal(pos))


def unique_name(base):
    # Next free base_1, base_2 ... Never hands out a name another node already has.
    i = 1
    while nuke.toNode('%s_%d' % (base, i)) is not None:
        i += 1
    return '%s_%d' % (base, i)


def free_name(name):
    # name if free, else name1, name2 ... (what Nuke itself does on a paste).
    if nuke.toNode(name) is None:
        return name
    i = 1
    while nuke.toNode('%s%d' % (name, i)) is not None:
        i += 1
    return '%s%d' % (name, i)


def base_of(connect):
    # The name the user typed (plate), kept on the node so children and pastes keep the same title.
    if 'connectBase' in connect.knobs() and connect['connectBase'].value():
        return connect['connectBase'].value()
    return re.sub(r'(_parent|_child|_head|_tail|_connect_parent|_connect_child)\d*$', '', connect.name())


def backdrop_colours(rng=random):
    # (fill, text) colours for a new Backdrop, as 0xRRGGBBAA: a random hue, with the text white on a
    # dark fill and black on a light one.
    red, green, blue = colorsys.hsv_to_rgb(rng.random(), rng.uniform(0.35, 0.7), rng.uniform(0.25, 0.95))
    light = 0.2126 * red + 0.7152 * green + 0.0722 * blue > 0.5
    fill = (int(round(red * 255)) << 24) | (int(round(green * 255)) << 16) | (int(round(blue * 255)) << 8) | 0xff
    return fill, 0x000000ff if light else 0xffffffff


def backdrop_around(nodes, label):
    # A Backdrop behind `nodes` with the label on top: 30 px each side, room above for the label.
    # Each one gets its own random colour (see backdrop_colours). Made with TCL.
    fill, ink = backdrop_colours()
    left = min(x.xpos() for x in nodes)
    top = min(x.ypos() for x in nodes)
    right = max(x.xpos() + x.screenWidth() for x in nodes)
    bottom = max(x.ypos() + x.screenHeight() for x in nodes)
    text = ''.join(('\\' + c) if c in '\\"$[]' else c for c in label)
    nuke.tcl('BackdropNode {xpos %d ypos %d bdwidth %d bdheight %d label "%s" note_font_size 40 '
             'tile_color 0x%08x note_font_color 0x%08x selected false}'
             % (left - 30, top - 70, right - left + 60, bottom - top + 100, text, fill, ink))


_VERSION = re.compile(r'(?<![A-Za-z0-9])[vV]\d{1,4}(?![A-Za-z0-9])')


def version_of(path):
    # The last version in a file path, as written there (v1, v001, V0001), or '' when there is none.
    found = _VERSION.findall(path or '')
    return found[-1] if found else ''


def roomy_rect(left, top, right, bottom):
    # (xpos, ypos, width, height) of a Backdrop around a box: at least 3 times its width and 2 times its
    # height, the box centred across and with 70 px above it for the title. Never smaller than the
    # snug fit (30 px each side).
    width = max(3 * (right - left), right - left + 60)
    height = max(2 * (bottom - top), bottom - top + 30) + 70
    return (left - (width - (right - left)) // 2, top - 70, width, height)


def top_z_order():
    # One above the highest z-order of the Backdrops already in the graph, so a new one is drawn over them.
    try:
        return max([int(x['z_order'].value()) for x in nuke.allNodes('BackdropNode')] + [0]) + 1
    except Exception:
        return 1


def roomy_backdrop(nodes, label, z_order, colours=None):
    # A Backdrop over `nodes` sized by roomy_rect, drawn at z_order. Made with TCL. colours = (fill, ink);
    # without it the Backdrop gets its own random colour.
    fill, ink = colours or backdrop_colours()
    left = min(x.xpos() for x in nodes)
    top = min(x.ypos() for x in nodes)
    right = max(x.xpos() + x.screenWidth() for x in nodes)
    bottom = max(x.ypos() + x.screenHeight() for x in nodes)
    xpos, ypos, width, height = roomy_rect(left, top, right, bottom)
    text = ''.join(('\\' + c) if c in '\\"$[]' else c for c in label)
    nuke.tcl('BackdropNode {xpos %d ypos %d bdwidth %d bdheight %d label "%s" note_font_size 40 '
             'tile_color 0x%08x note_font_color 0x%08x z_order %d selected false}'
             % (xpos, ypos, width, height, text, fill, ink, z_order))


def tidy_backdrops(reads, others, label, by_version=True, colours=None):
    # Tidy's "Wrap in Backdrop". Every Read in `reads` gets a Backdrop of its own, titled with the version
    # in its file path (the Read's name when the path has none), or with `label` when by_version is off.
    # The nodes in `others` share one Backdrop with `label`. All are drawn over the Backdrops already in
    # the graph. colours = {} keeps each Backdrop's colour from one call to the next (a preview that is
    # rebuilt keeps its colours); without it every Backdrop gets a new random one.
    z = top_z_order()

    def pick(key):
        return None if colours is None else colours.setdefault(key, backdrop_colours())

    for x in reads:
        title = label
        if by_version:
            try:
                title = version_of(x['file'].value()) or x.name()
            except Exception:
                title = x.name()
        roomy_backdrop([x], title, z, pick(('read', x.name())))
        z += 1
    if others:
        roomy_backdrop(others, label, z, pick(('others',)))


def clean_name(text):
    # A node name from what was typed: letters, digits and underscores, anything else becomes an underscore.
    text = re.sub(r'[^A-Za-z0-9_]+', '_', (text or '').strip()).strip('_')
    return '_' + text if text[:1].isdigit() else text


def rename_knob(value):
    # The Name field. Typing a name there renames the node's whole group (see rename_group).
    knob = nuke.String_Knob('connectRename', 'Name')
    knob.setValue(value)
    knob.setTooltip('Renames this node and the rest of its group: the parent and all its children.')
    return knob


@undoable('Rename Connect group')
def rename_group(node):
    # Runs from the Name field of any node of a group. The parent becomes <name>_parent (a dummy is just
    # <name>) and the children <name>_child, <name>_child1 ...; every node keeps its wiring, and the
    # children are told the parent's new name. An empty name, or the same one, only restores the field.
    if 'connectRename' not in node.knobs():
        return
    typed = node['connectRename'].value()
    new = clean_name(typed)
    uid = uuid_of(node)
    members = [x for x in all_connects(group_of(node)) if uuid_of(x) == uid] if uid else [node]
    parent = next((x for x in members if not is_child_node(x)), None)
    kids = sorted([x for x in members if is_child_node(x)], key=lambda k: _natural(k.name()))
    base = base_of(parent if parent is not None else node)
    if not new or new == base:
        if typed != base:
            node['connectRename'].setValue(base)
        return
    ordered = ([parent] if parent is not None else []) + kids
    for x in ordered:
        if 'connectBase' in x.knobs():
            x['connectBase'].setValue(new)
    for x in ordered:
        if is_child_node(x):
            title = title_for(new, 'child')
        else:
            title = new if is_dummy(x) else title_for(new, 'parent')
        if 'connectTitle' in x.knobs():
            x['connectTitle'].setValue(title)
        if x.name() != title:
            x.setName(free_name(title))
    if parent is not None:
        for kid in kids:
            kid['connectNode'].setValue(parent.name())
    for x in ordered:
        if 'connectRename' in x.knobs() and x['connectRename'].value() != new:
            x['connectRename'].setValue(new)


@undoable('Connect node')
def make_node(dummy=False, source=None, pos=None, base=None):
    # The dummy is the same node in a different colour. Point it at anything,
    # point Connect nodes at the dummy, and re-pointing the dummy moves them all.
    ref = source
    if ref is None:
        sel = nuke.selectedNodes()
        ref = sel[0] if len(sel) == 1 else None

    is_child = source is not None and 'connectNode' in source.knobs()
    role = 'child' if is_child else 'parent'
    title = ''
    if base is None and is_child:
        base = base_of(source)
    if base:
        title = title_for(base, role)
        name = free_name(title)
    else:
        name = unique_name('Connect_Node')
    if dummy:
        # Cancel stops creation. An empty answer keeps the default name.
        answer = nuke.getInput('Dummy node name', 'Dummy_Node_1')
        if answer is None:
            return None
        name = answer.strip().replace(' ', '_') or 'Dummy_Node_1'
        title = name
        if nuke.toNode(name) is not None:
            name = unique_name(name.rstrip('0123456789_') or 'Dummy_Node')
    # Every Connect node is a NoOp tile, whatever it points at (a Camera too).
    n = nuke.nodes.NoOp(name=name)
    n['hide_input'].setValue(is_child)
    n['label'].setValue(node_label(False, dummy))
    # The name line on the node shows the stable title, never Nuke's numbered name (plate_child1).
    n['autolabel'].setValue("nuke.thisNode()['connectTitle'].value() or nuke.thisNode().name()")
    n['tile_color'].setValue(BROKEN_COLOR)
    n['note_font_size'].setValue(LABEL_SIZE)
    if pos is not None:
        n.setXYpos(pos[0], pos[1])
    elif ref is not None:
        # Just to the right of the source (or the single selected node).
        n.setXYpos(ref.xpos() + ref.screenWidth() + 30, ref.ypos())

    n.addKnob(nuke.Tab_Knob('User'))
    # Saved with the node: it is what re-wires a pasted or loaded node.
    # Connect Node is what re-wires a pasted node, so it stays but is hidden: editing it would disconnect.
    target_knob = nuke.String_Knob('connectNode', 'Connect Node')
    target_knob.setFlag(nuke.INVISIBLE)
    n.addKnob(target_knob)
    n.addKnob(rename_knob(base or name))
    n.addKnob(nuke.Text_Knob('parentInfo', 'Connected To', 'Nothing'))

    title_knob = nuke.String_Knob('connectTitle', 'Title')
    title_knob.setFlag(nuke.INVISIBLE)
    n.addKnob(title_knob)
    title_knob.setValue(title or name)

    base_knob = nuke.String_Knob('connectBase', 'Base Name')
    base_knob.setFlag(nuke.INVISIBLE)
    n.addKnob(base_knob)
    if base or dummy:
        base_knob.setValue(base or name)    # a dummy's name is the base its children are named after

    marker = nuke.Boolean_Knob('isDummy', 'is dummy')
    marker.setValue(dummy)
    marker.setFlag(nuke.INVISIBLE)
    n.addKnob(marker)

    # Two titled rows: what this node points at, then what you can make or find from it.
    # Children get no Create Child (the parent makes them); a dummy gets Select Users.
    groups = [
        ('divSource', 'Source', [
            ('pickSelected', 'Pick Selected Node'),
            ('pickFavourite', 'Pick Favourite'),
            ('goToParent', 'Go to Parent'),
            ('openSource', 'Open Properties'),
        ]),
        ('divConnects', 'Connects', (
            [] if is_child else [('createChild', 'Create Child')]
        ) + [
            ('addFavourite', 'Add to Favourites'),
            ('listAll', 'List All Connects'),
        ] + ([('selectUsers', 'Select Users')] if dummy else [])),
    ]
    for div_name, div_label, buttons in groups:
        n.addKnob(nuke.Text_Knob(div_name, div_label))
        for i, (knob_name, label) in enumerate(buttons):
            k = nuke.PyScript_Knob(knob_name, label)
            k.setCommand(BUTTON_CODE[knob_name])
            if i:
                k.clearFlag(nuke.STARTLINE)
            n.addKnob(k)

    n.addKnob(nuke.Text_Knob('divider', ''))
    n.addKnob(nuke.Text_Knob('created', '', 'Created by Sid'))

    # The identity knobs (source, UUID, role) come last, on purpose: a paste restores knobs in
    # saved order and the role is what triggers the node's checks, so everything else is already
    # back when it runs. The UUIDs, not the names, let a pasted node find its way back in any script.
    ensure_ids(n, child=is_child)
    if is_child:
        n['connectUUID'].setValue(ensure_ids(source))

    # Callbacks last, so they never fire while knobs are still being added.
    ok_color = DUMMY_COLOR if dummy else (CHILD_COLOR if is_child else CONNECT_COLOR)
    n['knobChanged'].setValue(CALLBACK.replace('OK_COLOR', hex(ok_color)))
    n['updateUI'].setValue(UPDATE)
    n['onCreate'].setValue(CREATE)

    if source is not None:
        # Same two steps as the Pick Selected Node button.
        n['connectNode'].setValue(source.name())
        n.setInput(0, source)
    if dummy:
        backdrop_around([n], title)
    return n


def children_of(node):
    return [x for x in all_connects() if up_of(x) is not None and up_of(x).fullName() == node.fullName()]


@undoable('Connect')
def connect_to(src, base=None, at=None):
    # First time on a node: a parent Connect (base_parent) next to it plus a child
    # (base_child) wired to the parent. Later times on the same node, or on any Connect
    # node: only one more child, wired to the same parent. Never a second parent.
    first_pair = False
    if 'connectNode' in src.knobs():
        parent = src
        up = up_of(src)
        if up is not None and 'connectNode' in up.knobs():
            parent = up
    else:
        parents = [x for x in children_of(src) if not is_dummy(x)]
        first_pair = not parents
        parent = parents[0] if parents else make_node(source=src, base=base or src.name())
    if parent is None:
        return None
    count = len(children_of(parent))
    child = make_node(source=parent, pos=(parent.xpos(), parent.ypos() + 80 + 60 * count))
    if first_pair and child is not None:
        backdrop_around([parent, child], base_of(parent))
    if at is not None and child is not None and not first_pair:
        # at = the mouse position in the graph: a child added to an existing parent is centred
        # there. The first pair stays next to the selected node.
        child.setXYpos(int(at[0] - child.screenWidth() / 2), int(at[1] - child.screenHeight() / 2))
    return child


def make_on_selected(at=None):
    sel = nuke.selectedNodes()
    if len(sel) != 1:
        nuke.message('Select exactly one node first, then try again.')
        return None
    return connect_to(sel[0], at=at)


_panel = None


def _close(widget):
    # A panel is destroyed with its parent window (a closed Properties panel, say), and closing the
    # dead one raises: that would stop Ctrl+Tab and the list from ever opening again.
    try:
        widget.close()
    except RuntimeError:
        pass


def list_all(broken_only=False):
    # Searchable, non-modal list, one group per parent or dummy with its children below it.
    # Orphans (a child whose parent is not in the script) form the last group.
    # Double-click a row to jump to that node.
    global _panel
    try:
        from PySide6 import QtWidgets, QtGui, QtCore
    except ImportError:
        from PySide2 import QtWidgets, QtGui, QtCore

    if not all_connects():
        nuke.message('No Connect nodes found.')
        return
    if _panel is not None:
        _close(_panel)

    dlg = QtWidgets.QDialog(QtWidgets.QApplication.activeWindow())
    dlg.setWindowTitle('Connect Nodes')
    dlg.resize(760, 460)
    layout = QtWidgets.QVBoxLayout(dlg)

    top = QtWidgets.QHBoxLayout()
    search = QtWidgets.QLineEdit()
    search.setPlaceholderText('Filter by node, type, source or status')
    top.addWidget(search)
    only_broken = QtWidgets.QCheckBox('Broken only')
    only_broken.setChecked(broken_only)
    top.addWidget(only_broken)
    layout.addLayout(top)

    table = QtWidgets.QTreeWidget()
    table.setHeaderLabels(['Node', 'Type', 'Source', 'Status'])
    table.setColumnWidth(0, 230)
    table.setColumnWidth(1, 90)
    table.setColumnWidth(2, 230)
    layout.addWidget(table)

    red = QtGui.QBrush(QtGui.QColor(230, 70, 70))
    header_colours = {'Parent': QtGui.QColor(31, 184, 200, 60), 'Dummy': QtGui.QColor(240, 144, 24, 60),
                      'No parent found': QtGui.QColor(230, 70, 70, 60)}

    def add_row(parent_item, node, kind, parent=None, count=None):
        ok, text = status_of(node, parent)
        info = describe(node)[0]
        label = kind if count is None else '%s (%d)' % (kind, count)
        item = QtWidgets.QTreeWidgetItem([title_of(node),
                                          label, info, 'OK' if ok else 'BROKEN: ' + text])
        item.setData(0, QtCore.Qt.UserRole, node.fullName())
        item.setData(1, QtCore.Qt.UserRole, parent.fullName() if parent is not None else '')
        if not ok:
            for col in range(4):
                item.setForeground(col, red)
        if parent_item is None:
            table.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
        return item, ok

    def fill(*_):
        table.clear()
        text = search.text().lower()
        groups, orphans = connect_groups()
        first = True
        for head, kids in groups + ([(None, orphans)] if orphans else []):
            rows = []
            for kid in kids:
                ok, status = status_of(kid, head)
                cells = [title_of(kid), 'Child', describe(kid)[0], status]
                rows.append((kid, ok, cells))
            head_ok = True if head is None else status_of(head)[0]
            head_cells = ['No parent found' if head is None else title_of(head),
                          'Dummy' if head is not None and is_dummy(head) else 'Parent',
                          describe(head)[0] if head is not None else '', '']
            if only_broken.isChecked():
                rows = [r for r in rows if not r[1]]
                if head_ok and not rows:
                    continue
            if text:
                rows = [r for r in rows if any(text in c.lower() for c in r[2])]
                if not rows and not any(text in c.lower() for c in head_cells):
                    continue
            if not first:
                spacer = QtWidgets.QTreeWidgetItem([''])
                spacer.setFlags(QtCore.Qt.NoItemFlags)
                spacer.setSizeHint(0, QtCore.QSize(0, 10))
                table.addTopLevelItem(spacer)
            first = False
            if head is None:
                item = QtWidgets.QTreeWidgetItem(['No parent found', 'Orphans', '', '%d child(ren)' % len(kids)])
                table.addTopLevelItem(item)
                for col in range(4):
                    item.setForeground(col, red)
            else:
                item, _ok = add_row(None, head, head_cells[1], count=len(kids))
            colour = header_colours[head_cells[1] if head is not None else 'No parent found']
            for col in range(4):
                item.setBackground(col, QtGui.QBrush(colour))
                font = item.font(col)
                font.setBold(True)
                item.setFont(col, font)
            for kid, _ok, _cells in rows:
                add_row(item, kid, 'Child', head)
            item.setExpanded(True)

    def picked():
        item = table.currentItem()
        name = item.data(0, QtCore.Qt.UserRole) if item is not None else None
        return nuke.toNode(name) if name else None

    def go_node(*_):
        node = picked()
        if node is not None:
            jump(node)

    def go_parent(*_):
        node = picked()
        up = up_of(node) if node is not None else None
        if up is not None:
            jump(up)

    def open_source(*_):
        node = picked()
        if node is not None:
            open_source_of(node)

    def repair_selected(*_):
        node = picked()
        if node is None:
            nuke.message('Pick a node in the list first.')
            return
        parent = nuke.toNode(table.currentItem().data(1, QtCore.Qt.UserRole) or '')
        ok, text = repair(node, parent)
        if not ok:
            nuke.message(text)
        fill()

    def repair_all(*_):
        repair_all_broken()
        fill()

    row_buttons = QtWidgets.QHBoxLayout()
    for label, func in [('Go to Node', go_node), ('Go to Parent', go_parent), ('Open Source', open_source),
                        ('Repair Selected', repair_selected), ('Repair All Broken', repair_all),
                        ('Refresh', fill)]:
        button = QtWidgets.QPushButton(label)
        button.clicked.connect(func)
        row_buttons.addWidget(button)
    layout.addLayout(row_buttons)

    search.textChanged.connect(fill)
    only_broken.toggled.connect(fill)
    table.itemDoubleClicked.connect(go_node)
    fill()
    _panel = dlg
    dlg.show()


def list_broken():
    # The Connect list showing only the broken groups.
    groups, orphans = connect_groups()
    broken = orphans or any(up_of(parent) is None or not all(status_of(k, parent)[0] for k in kids)
                            for parent, kids in groups)
    if not broken:
        nuke.message('No broken Connect nodes.')
        return
    list_all(broken_only=True)


def _rows(pos, height):
    # Splits the nodes into rows: nodes whose vertical spans overlap share a row. Returns lists of
    # indexes, top row first.
    rows = []
    bottom = None
    for i in sorted(range(len(pos)), key=lambda k: pos[k][1]):
        if rows and pos[i][1] < bottom:
            rows[-1].append(i)
            bottom = max(bottom, pos[i][1] + height[i])
        else:
            rows.append([i])
            bottom = pos[i][1] + height[i]
    return rows


def tidy_positions(rects, h_align='Off', v_align='Off', h_space=0, v_space=0, gap=TIDY_GAP, mirror='Off'):
    # The layout maths of Tidy, with no Nuke in it. rects = [(x, y, width, height), ...]; returns the
    # new (x, y) of each, in the same order.
    #   mirror: Horizontal flips left and right, Vertical flips top and bottom, Both does both. It is
    #   done first, in place: the selection's box stays where it is and every node keeps its own size.
    #   h_align: Top / Centre / Bottom puts the nodes on one horizontal line (same Y).
    #   v_align: Left / Centre / Right puts them on one vertical line (same X).
    #   h_space / v_space (ignored along an axis the other alignment has fixed: not h_space with a column,
    #   not v_space with a row): 0 leaves that axis alone; above 0 every gap between neighbouring nodes along
    #   it is made exactly that wide (never less than gap) and the group stays centred on where it was,
    #   so the first and last node move. h_space works on each row of nodes on its own (a row = nodes
    #   whose heights overlap), centred on that row, so a row spreads both left and right of its centre.
    # Nodes that are still closer than gap are then pushed apart along the line they were aligned
    # on, or along the shorter way out when neither or both alignments are on.
    n = len(rects)
    pos = [[float(r[0]), float(r[1])] for r in rects]
    width = [float(r[2]) for r in rects]
    height = [float(r[3]) for r in rects]
    if n == 0:
        return []

    if mirror in ('Horizontal', 'Both'):
        flip = min(q[0] for q in pos) + max(pos[i][0] + width[i] for i in range(n))
        for i in range(n):
            pos[i][0] = flip - pos[i][0] - width[i]
    if mirror in ('Vertical', 'Both'):
        flip = min(q[1] for q in pos) + max(pos[i][1] + height[i] for i in range(n))
        for i in range(n):
            pos[i][1] = flip - pos[i][1] - height[i]

    if h_align == 'Top':
        top = min(q[1] for q in pos)
        for q in pos:
            q[1] = top
    elif h_align == 'Bottom':
        bottom = max(pos[i][1] + height[i] for i in range(n))
        for i in range(n):
            pos[i][1] = bottom - height[i]
    elif h_align == 'Centre':
        mid = sum(pos[i][1] + height[i] / 2.0 for i in range(n)) / n
        for i in range(n):
            pos[i][1] = mid - height[i] / 2.0
    if v_align == 'Left':
        left = min(q[0] for q in pos)
        for q in pos:
            q[0] = left
    elif v_align == 'Right':
        right = max(pos[i][0] + width[i] for i in range(n))
        for i in range(n):
            pos[i][0] = right - width[i]
    elif v_align == 'Centre':
        mid = sum(pos[i][0] + width[i] / 2.0 for i in range(n)) / n
        for i in range(n):
            pos[i][0] = mid - width[i] / 2.0

    for axis, size, space in ((0, width, h_space), (1, height, v_space)):
        if space <= 0 or n < 2:
            continue
        if (axis == 0 and v_align != 'Off') or (axis == 1 and h_align != 'Off'):
            continue        # a column cannot be spread sideways, nor a row up and down: the alignment wins
        space = max(float(space), float(gap))
        for line in (_rows(pos, height) if axis == 0 else [list(range(n))]):
            order = sorted(line, key=lambda i: pos[i][axis])
            start = min(pos[i][axis] for i in line)
            end = max(pos[i][axis] + size[i] for i in line)
            total = sum(size[i] for i in line) + space * (len(line) - 1)
            at = (start + end) / 2.0 - total / 2.0
            for i in order:
                pos[i][axis] = at
                at += size[i] + space

    along_x = h_align != 'Off' and v_align == 'Off'
    along_y = v_align != 'Off' and h_align == 'Off'
    for _ in range(200):
        moved = False
        for a in range(n):
            for b in range(a + 1, n):
                over_x = min(pos[a][0] + width[a], pos[b][0] + width[b]) - max(pos[a][0], pos[b][0]) + gap
                over_y = min(pos[a][1] + height[a], pos[b][1] + height[b]) - max(pos[a][1], pos[b][1]) + gap
                if over_x <= 0 or over_y <= 0:
                    continue
                axis = 0 if along_x or (not along_y and over_x <= over_y) else 1
                size = width if axis == 0 else height
                first, second = (a, b) if (pos[a][axis], a) <= (pos[b][axis], b) else (b, a)
                pos[second][axis] = pos[first][axis] + size[first] + gap
                moved = True
        if not moved:
            break
    return [(q[0], q[1]) for q in pos]


def fit_dialog():
    # Resizes the modal dialog that is open to the knobs showing now, so knobs shown or hidden after it
    # opened (Tidy's Backdrop options) neither push the rest out of view nor leave empty space.
    try:
        from PySide6 import QtWidgets
    except ImportError:
        try:
            from PySide2 import QtWidgets
        except ImportError:
            return
    dialog = QtWidgets.QApplication.activeModalWidget()
    if dialog is not None:
        dialog.setMinimumSize(0, 0)
        dialog.adjustSize()


def tidy_kind(is_read, in_backdrop, in_selected_backdrop, wanted):
    # What Wrap in Backdrop does for one tidied node: 'read' (a Backdrop of its own), 'plain' (shares the
    # one Backdrop of the other nodes) or 'none' (no new Backdrop). A Read already inside a Backdrop gets
    # none unless it was asked for (wanted); another node inside a selected Backdrop is covered by it.
    if is_read:
        return 'read' if (not in_backdrop or wanted) else 'none'
    return 'none' if in_selected_backdrop else 'plain'


def node_in_box(rect, box):
    # True when the centre of a node (x, y, width, height) is inside a Backdrop's box (x, y, width, height).
    cx = rect[0] + rect[2] / 2.0
    cy = rect[1] + rect[3] / 2.0
    return box[0] <= cx <= box[0] + box[2] and box[1] <= cy <= box[1] + box[3]


def tidy_units(rects, kinds, wrap):
    # What Tidy lays out. rects = [(x, y, width, height), ...] of the nodes, kinds = [tidy_kind(...), ...].
    # Returns [(member indexes, (x, y, width, height)), ...]: the nodes that move together and the space
    # they take up.
    #   Wrap off: every node alone, its own box.
    #   Wrap on: every 'read' alone, with the box of the Backdrop it will get. The 'plain' nodes get one
    #   shared Backdrop; they move as one block when there are such Reads (so their Backdrop cannot land
    #   on a Read's), and alone when there are none (so they can still be aligned among themselves).
    #   'none' nodes are always alone, their own box.
    def box(indexes):
        return roomy_rect(min(rects[i][0] for i in indexes), min(rects[i][1] for i in indexes),
                          max(rects[i][0] + rects[i][2] for i in indexes),
                          max(rects[i][1] + rects[i][3] for i in indexes))

    count = range(len(rects))
    if not wrap:
        return [([i], tuple(rects[i])) for i in count]
    units = [([i], box([i])) for i in count if kinds[i] == 'read']
    plain = [i for i in count if kinds[i] == 'plain']
    if plain and units:
        units.append((plain, box(plain)))
    else:
        units += [([i], tuple(rects[i])) for i in plain]
    return units + [([i], tuple(rects[i])) for i in count if kinds[i] == 'none']


def tidy_layout(rects, kinds, groups, wrap, h_align='Off', v_align='Off', h_space=0, v_space=0, mirror='Off'):
    # The whole layout of Tidy, with no Nuke in it: the new (x, y) of every node, in the order of rects.
    # groups = [[node indexes], ...] are the contents of the selected Backdrops. The nodes of a group are
    # tidied among themselves, each group on its own, so a node never leaves its group. The groups (each
    # as the box its Backdrop will have once fitted to it) are then aligned and spaced as units, together
    # with the nodes that are in no group; a group moves with its nodes unchanged.
    # With no groups this is the plain layout of the nodes.
    def lay(indexes):
        units = tidy_units([rects[i] for i in indexes], [kinds[i] for i in indexes], wrap)
        placed = tidy_positions([u[1] for u in units], h_align, v_align, h_space, v_space, mirror=mirror)
        out = {}
        for (members, rect), (x, y) in zip(units, placed):
            for m in members:
                out[indexes[m]] = (rects[indexes[m]][0] + x - rect[0], rects[indexes[m]][1] + y - rect[1])
        return out

    pos = {}
    units = []
    for group in groups:
        pos.update(lay(group))
        left = min(pos[i][0] for i in group)
        top = min(pos[i][1] for i in group)
        right = max(pos[i][0] + rects[i][2] for i in group)
        bottom = max(pos[i][1] + rects[i][3] for i in group)
        units.append((list(group), (left - 30, top - 70, right - left + 60, bottom - top + 100)))
    grouped = set(i for group in groups for i in group)
    loose = [i for i in range(len(rects)) if i not in grouped]
    for members, rect in tidy_units([rects[i] for i in loose], [kinds[i] for i in loose], wrap):
        units.append(([loose[m] for m in members], rect))
    for i in loose:
        pos[i] = (rects[i][0], rects[i][1])
    placed = tidy_positions([u[1] for u in units], h_align, v_align, h_space, v_space, mirror=mirror)
    for (members, rect), (x, y) in zip(units, placed):
        for i in members:
            pos[i] = (pos[i][0] + x - rect[0], pos[i][1] + y - rect[1])
    return [pos[i] for i in range(len(rects))]


def fit_backdrop(backdrop, nodes):
    # Resizes a Backdrop to wrap `nodes` with the usual margin (30 px each side, room above for the title).
    left = min(x.xpos() for x in nodes)
    top = min(x.ypos() for x in nodes)
    right = max(x.xpos() + x.screenWidth() for x in nodes)
    bottom = max(x.ypos() + x.screenHeight() for x in nodes)
    backdrop.setXYpos(left - 30, top - 70)
    backdrop['bdwidth'].setValue(right - left + 60)
    backdrop['bdheight'].setValue(bottom - top + 100)


@undoable('Tidy nodes')
def tidy():
    # Tidies the selected nodes, whatever they are: align them on a row and / or a column, space
    # them at an exact spacing, keep them from overlapping, and optionally put a Backdrop behind them.
    # A selected Backdrop stands for the nodes inside it: they are tidied and it is resized to fit them.
    # Only the tidied nodes are considered: other Backdrops in the graph are left alone and ignored.
    everything = nuke.allNodes()
    backdrops = [x for x in everything if x.Class() == 'BackdropNode']
    chosen = [x for x in nuke.selectedNodes() if x.Class() == 'BackdropNode']

    def box_of(x):
        return (x.xpos(), x.ypos(), x['bdwidth'].value(), x['bdheight'].value())

    def rect_of(x):
        return (x.xpos(), x.ypos(), x.screenWidth(), x.screenHeight())

    nodes = [x for x in nuke.selectedNodes() if x.Class() != 'BackdropNode']
    names = set(x.fullName() for x in nodes)
    home = {}               # fullName of a tidied node -> the selected Backdrop it is in
    for back in chosen:
        for x in everything:
            if x.Class() == 'BackdropNode':
                continue
            if node_in_box(rect_of(x), box_of(back)):
                if x.fullName() not in names:
                    nodes.append(x)
                    names.add(x.fullName())
                home.setdefault(x.fullName(), back)
    if not nodes:
        nuke.message('No nodes selected.')
        return
    import nukescripts
    preview = nuke.Boolean_Knob('livePreview', 'Live Preview')
    preview.setValue(False)
    preview.setTooltip('Shows the result in the graph while you change the options. Off: nothing moves until OK.')
    h_align = nuke.Enumeration_Knob('hAlign', 'Horizontal align (one row)', ['Off', 'Top', 'Centre', 'Bottom'])
    v_align = nuke.Enumeration_Knob('vAlign', 'Vertical align (one column)', ['Off', 'Left', 'Centre', 'Right'])
    h_space = nuke.Double_Knob('hSpace', 'Horizontal spacing')
    v_space = nuke.Double_Knob('vSpace', 'Vertical spacing')
    for knob in (h_space, v_space):
        knob.setRange(0, 300)
        knob.setValue(0)
        knob.setTooltip('The exact gap between neighbouring nodes, in graph units. 0 leaves the spacing alone. '
                        'The group stays centred where it was, so the first and last node move.')
    mirror = nuke.Enumeration_Knob('mirror', 'Mirror (in place)', ['Off', 'Horizontal', 'Vertical', 'Both'])
    mirror.setTooltip('Flips the layout of the selected nodes left-right and / or top-bottom, where it is.')
    wrap = nuke.Boolean_Knob('wrap', 'Wrap in Backdrop')
    wrap.setValue(False)
    wrap.setFlag(nuke.STARTLINE)
    wrap.setTooltip('Each Read gets a Backdrop of its own. Backdrops are laid out so they never overlap: the '
                    'spacing is worked out from the size of the Backdrops, not of the nodes.')
    by_version = nuke.Boolean_Knob('byVersion', 'Name by version')
    by_version.setValue(True)
    by_version.setFlag(nuke.STARTLINE)
    by_version.setTooltip('On: a Read\'s Backdrop is named after the version in its file path (v003), or after '
                          'the Read when the path has none. Off: it takes the name typed in Label.')
    label = nuke.String_Knob('backdropLabel', 'Label', 'Tidy')
    label.setFlag(nuke.STARTLINE)
    rects = [rect_of(x) for x in nodes]
    reads = [x.Class() == 'Read' for x in nodes]
    # A Read that is already inside a Backdrop gets no new one unless it is asked for here.
    sitting = [i for i in range(len(nodes)) if reads[i] and any(node_in_box(rects[i], box_of(b)) for b in backdrops)]
    ask = nuke.Boolean_Knob('readBackdrop', 'Reads already in a Backdrop')
    ask.setValue(False)
    ask.setFlag(nuke.STARTLINE)
    ask.setTooltip('A Read already inside a Backdrop gets no new one. Tick this to give them one each.')
    pick = nuke.Boolean_Knob('readPick', 'Choose Reads')
    pick.setValue(False)
    pick.setFlag(nuke.STARTLINE)
    pick.setTooltip('Pick which of those Reads get a Backdrop. Off: all of them do.')
    picks = {}
    for i in sitting:
        picks[i] = nuke.Boolean_Knob('readPick%d' % i, nodes[i].name())
        picks[i].setValue(True)
        picks[i].setFlag(nuke.STARTLINE)
    extra = [ask, pick] + [picks[i] for i in sitting]
    extra_names = [k.name() for k in extra]

    def wanted(i):
        return ask.value() and (not pick.value() or picks[i].value())

    def kinds():
        return [tidy_kind(reads[i], i in picks, nodes[i].fullName() in home, i in picks and wanted(i))
                for i in range(len(nodes))]

    # The contents of each selected Backdrop (nodes in two of them stay with the first).
    held = [(back, [i for i, x in enumerate(nodes) if home.get(x.fullName()) is back]) for back in chosen]
    held = [(back, group) for back, group in held if group]
    groups = [group for _, group in held]

    colours = {}
    previews = []           # the Backdrops Wrap in Backdrop has made so far (rebuilt on every change)
    saved = [(back, (back.xpos(), back.ypos(), back['bdwidth'].value(), back['bdheight'].value()))
             for back, _ in held]

    def clear_previews():
        while previews:
            try:
                nuke.delete(previews.pop())
            except Exception:
                pass

    def layout():
        # Everything laid out again from where it started, as it will be left: the nodes, the selected
        # Backdrops resized to fit them, and (with Wrap on) the Backdrops made for the Reads and the rest.
        # With Wrap on, what is spaced and kept from overlapping is the Backdrop each unit will get, and
        # the nodes move with their Backdrop.
        placed = tidy_layout(rects, kinds(), groups, wrap.value(), h_align.value(), v_align.value(),
                             round(h_space.value()), round(v_space.value()), mirror.value())
        for node, (x, y) in zip(nodes, placed):
            node.setXYpos(int(round(x)), int(round(y)))
        for back, group in held:
            fit_backdrop(back, [nodes[i] for i in group])
        clear_previews()
        if wrap.value():
            known = set(x.fullName() for x in nuke.allNodes('BackdropNode'))
            kind = kinds()
            tidy_backdrops([x for x, k in zip(nodes, kind) if k == 'read'],
                           [x for x, k in zip(nodes, kind) if k == 'plain'],
                           label.value(), by_version.value(), colours)
            previews.extend(x for x in nuke.allNodes('BackdropNode') if x.fullName() not in known)

    def restore():
        # The graph as it was when Tidy was opened: nodes and selected Backdrops back, previews gone.
        clear_previews()
        for node, r in zip(nodes, rects):
            node.setXYpos(int(round(r[0])), int(round(r[1])))
        for back, (x, y, w, h) in saved:
            back.setXYpos(x, y)
            back['bdwidth'].setValue(w)
            back['bdheight'].setValue(h)

    def show():
        # The Backdrop options show only while Wrap in Backdrop is ticked, each one under the one before.
        on = wrap.value()
        by_version.setVisible(on)
        label.setVisible(on)
        ask.setVisible(on and bool(sitting))
        pick.setVisible(on and bool(sitting) and ask.value())
        for knob in picks.values():
            knob.setVisible(on and ask.value() and pick.value())
        try:
            fit_dialog()
            defer(fit_dialog)           # again once the dialog has laid out the knobs
        except Exception:
            pass

    class TidyPanel(nukescripts.PythonPanel):
        # With Live Preview on, every change lays everything out again, so the graph follows the options
        # while the dialog is open. With it off nothing moves until OK.
        def knobChanged(self, knob):
            if knob.name() in ('hAlign', 'vAlign', 'hSpace', 'vSpace', 'mirror', 'wrap', 'byVersion',
                               'backdropLabel', 'livePreview') or knob.name() in extra_names:
                if preview.value():
                    layout()
                elif knob.name() == 'livePreview':
                    restore()
                show()

    panel = TidyPanel('Tidy %d selected node(s)' % len(nodes))
    for knob in (preview, h_align, v_align, h_space, v_space, mirror, wrap, by_version, label):
        panel.addKnob(knob)
    for knob in extra:
        panel.addKnob(knob)
    show()
    if not panel.showModalDialog():
        restore()
        return
    layout()            # what the preview shows, or (with Live Preview off) the result for the first time


_UPDATE_CODE = compile(CALLBACK.replace('OK_COLOR', hex(CONNECT_COLOR)), '<connect update>', 'exec')


def on_update():
    # Called by an older Connect node's own updateUI until the node has been settled: the node does what its
    # callback does for any change (wire to its source or parent, take its children, show its state), then the
    # marker is set so this is not called again for this copy of the node. The code is compiled once, here.
    node = nuke.thisNode()
    exec(_UPDATE_CODE, {'nuke': nuke})
    ensure_ids(node)
    if not node['connectChecked'].value():
        node['connectChecked'].setValue('1')


def _parent_like(x, me=None):
    # A live Connect that can be a child's parent: a parent or dummy (not a child), and not `me`.
    x = live(x)
    return x is not None and x.fullName() != me and 'connectUUID' in x.knobs() and 'connectRole' in x.knobs() \
        and x['connectRole'].value() != 'child'


def connects_with_uuid(node, uid):
    # The Connect nodes of node's graph level that carry this UUID, found with TCL so that no Python object is
    # made for the nodes that do not (a whole-graph allNodes would make one for every node in the script).
    group = group_of(node)
    script = ('set r {}; foreach n [nodes] {if {[lsearch [knobs $n] connectUUID] >= 0 && '
              '[value $n.connectUUID] eq {%s}} {lappend r [value $n.name]}}; set r' % uid)
    if group is not None and group.Class() != 'Root':
        with group:
            return [x for x in (nuke.toNode(name) for name in nuke.tcl(script).split()) if live(x) is not None]
    return [x for x in (nuke.toNode(name) for name in nuke.tcl(script).split()) if live(x) is not None]


def heal(node):
    # Puts one Connect node right after it was created (a paste, a load, an undo): wired to its source
    # (parent / dummy) or to its parent (child). It reads only the node's saved knobs and the graph, never
    # a marker of its own, so it is safe to run again and again, and it works on a node made by any version.
    # A node that is already right costs a few knob reads and no search of the graph.
    # Returns False when the node is still being restored (its identity knobs are not all there yet).
    if live(node) is None:
        return True
    have = node.knobs()
    if 'connectNode' not in have:
        return True                                 # not a Connect node
    if 'connectUUID' not in have or 'connectRole' not in have:
        return False
    me = node.fullName()
    uid, name = node['connectUUID'].value(), node['connectNode'].value()
    cur = up_of(node)
    if node['connectRole'].value() == 'child':
        target = cur if _parent_like(cur, me) else None
        if target is None:
            named = live(nuke.toNode(name)) if name else None
            if _parent_like(named, me) and uuid_of(named) == uid:
                target = named
            elif uid:
                target = next((x for x in connects_with_uuid(node, uid) if _parent_like(x, me)), None)
        if target is not None:
            if uid != uuid_of(target):
                node['connectUUID'].setValue(uuid_of(target))
            if cur is None or cur.fullName() != target.fullName():
                node.setInput(0, target)
            if name != target.name():
                node['connectNode'].setValue(target.name())
    else:
        same = [x for x in connects_with_uuid(node, uid) if x.fullName() != me] if uid else []
        owners = [x for x in same if not is_child_node(x)]
        if owners:
            demote(node, owners[0])                 # a copy of a parent pasted in the same graph
        else:
            source = live(nuke.toNode(name)) if name else None
            if cur is None and source is not None and source.fullName() != me:
                node.setInput(0, source)
            elif cur is not None and name != cur.name():
                node['connectNode'].setValue(cur.name())    # the source was renamed: the name follows the wire
            for x in same:                          # children that were waiting for this parent
                if is_child_node(x) and up_of(x) is None:
                    _rewire(x, node)
    if 'connectChecked' in node.knobs() and not node['connectChecked'].value():
        node['connectChecked'].setValue('1')
    refresh_display(node, CONNECT_COLOR)
    refresh_below(node)
    return True


_pending = []       # Connect-capable nodes (NoOp, Dot) created and not settled yet
_tries = {}         # full name -> how many times settle_pending has looked at it


def defer(func):
    # Runs func once Nuke is idle again, whichever way this Nuke offers that. When it offers none, nothing
    # is lost: settle_pending also runs on the next UI update and the next knob change.
    for name in ('executeDeferred', 'executeInMainThread'):
        call = getattr(nuke, name, None)
        if call is not None:
            try:
                call(func)
                return True
            except Exception:
                pass
    return False


def settle_pending():
    # Runs after a paste or load has finished (see after_create) and again on later UI events and knob
    # changes while a node is still waiting. Parents first, so a pasted pair is settled in the right order.
    todo = [x for x in _pending if live(x) is not None]
    del _pending[:]
    todo.sort(key=lambda x: 'connectRole' in x.knobs() and x['connectRole'].value() == 'child')
    for node in todo:
        try:
            done = heal(node)
        except Exception:
            import traceback
            traceback.print_exc()
            done = True
        if live(node) is None:
            continue
        key = node.fullName()
        _tries[key] = _tries.get(key, 0) + 1
        # A Connect node is looked at twice, the second time on a later event: a paste can still wire it to
        # the selected node after the first look. A half restored one is looked at up to 20 times. A plain
        # node is done at once.
        limit = 20 if not done else 2 if 'connectNode' in node.knobs() else 1
        if _tries[key] < limit:
            _pending.append(node)
        else:
            _tries.pop(key, None)


def _poke(*_args):
    # Global updateUI / knobChanged: costs one list test unless a node is waiting.
    if _pending:
        settle_pending()


def after_create(node):
    # Global onCreate of every NoOp and Dot (see install_create_hook). Whether it is a Connect node is not
    # asked here: a pasted node may not have its knobs yet. It is queued, and settled once the paste is done
    # (deferred), which finds the plain ones and drops them. Only in the interface: a script loaded in a
    # terminal keeps the wires it was saved with.
    if nuke.GUI:
        if node not in _pending:
            _pending.append(node)
        defer(settle_pending)


def _created_anywhere():
    after_create(nuke.thisNode())


_create_hook_installed = False


def install_create_hook():
    # Menu: settles every pasted Connect node whatever version it was made with, so no node needs updating.
    # onUserCreate, not onCreate: it fires for a node the user makes (a paste included) and not for the nodes
    # a tool builds inside its own Group, so no other tool pays for it. Three triggers settle a waiting node:
    # the deferred call after the create, the next UI update and the next knob change.
    global _create_hook_installed
    if not _create_hook_installed:
        for node_class in ('NoOp', 'Dot'):
            nuke.addOnUserCreate(_created_anywhere, nodeClass=node_class)
        nuke.addUpdateUI(_poke)
        nuke.addKnobChanged(_poke)
        _create_hook_installed = True


def refresh_display(n, ok_color):
    # The info line, tile colour and remembered source of one Connect node. Writes only what changed.
    info, ok = describe(n)
    is_dot = n.Class() == 'Dot'
    current = n['label'].value()
    if parent_gap(n):
        # The label shows the wire, so it would say "Connected to ..." for a child wired to the wrong node.
        if current != broken_label(is_dot) and current in [node_label(is_dot, dummy) for dummy in (False, True)]:
            n['label'].setValue(broken_label(is_dot))
    elif current == broken_label(is_dot):
        n['label'].setValue(node_label(is_dot))
    color = 0xFF000000 if not ok else tint_color(n, role_color(n, ok_color))
    src = real_source(n)
    if src is not None and 'connectSource' in n.knobs() and n['connectSource'].value() != src.name():
        n['connectSource'].setValue(src.name())
    if 'parentInfo' in n.knobs() and n['parentInfo'].value() != info:
        n['parentInfo'].setValue(info)
    if n['tile_color'].value() != color:
        n['tile_color'].setValue(color)


def refresh_below(node):
    # Redoes the display of the Connect nodes wired below node, and of theirs in turn. It follows the
    # wires only (never the whole graph) and visits each node once.
    seen = set()
    todo = [node]
    while todo:
        for x in todo.pop().dependent(nuke.INPUTS | nuke.HIDDEN_INPUTS, False):
            if live(x) is None or x.fullName() in seen or 'connectNode' not in x.knobs():
                continue
            seen.add(x.fullName())
            refresh_display(x, CONNECT_COLOR)
            todo.append(x)


def real_source(node):
    # Follows Connect and dummy nodes to the real node behind them.
    src = up_of(node)
    hops = 0
    while src is not None and 'connectNode' in src.knobs() and hops < 20:
        src = up_of(src)
        hops += 1
    return None if src is not None and 'connectNode' in src.knobs() else src


def open_source_of(node):
    # Opens the real source's properties, skipping the Connect nodes in between.
    src = real_source(node)
    if src is None:
        nuke.message('Nothing to open: this node does not lead to a real source.')
        return
    src.showControlPanel()


def open_selected_source():
    # Opens the properties of every selected node: a Connect or dummy node opens the real source
    # it leads to, any other node opens its own.
    sel = nuke.selectedNodes()
    if not sel:
        nuke.message('No nodes selected.')
        return
    for node in sel:
        if 'connectNode' in node.knobs():
            open_source_of(node)
        else:
            node.showControlPanel()


def go_to_parent(node):
    up = up_of(node)
    if up is None:
        nuke.message('This node has no parent.')
        return
    jump(up)


def select_users(node):
    # For a dummy: selects every Connect node wired to it.
    users = [x for x in all_connects() if up_of(x) is not None and up_of(x).fullName() == node.fullName()]
    if not users:
        nuke.message('No Connect nodes use ' + node.name() + '.')
        return
    for x in nuke.allNodes():
        x.setSelected(False)
    for x in users:
        x.setSelected(True)
    nuke.message('%d node(s) use %s:\n%s' % (len(users), node.name(), '\n'.join(x.name() for x in users)))


def pick_favourite():
    # Called from the Pick Favourite button on a Connect or dummy node.
    n = nuke.thisNode()
    nodes = [node for _entry, node in fav_entries() if node.fullName() != n.fullName() and not is_child_node(node)]
    if not nodes:
        nuke.message('No favourites yet. Open Favourites panel and click Add Selected.')
        return
    names = [x.fullName() for x in nodes]
    panel = nuke.Panel('Pick Favourite')
    panel.addEnumerationPulldown('Favourite', ' '.join(names))
    if panel.show():
        point_at(n, nodes[names.index(panel.value('Favourite'))])


FAV_STORE = 'Connect_Favourites'    # the node that holds this script's favourites, with its Backdrop


def _fav_store():
    # The store node of the open script, or None before the first favourite is added. Found by its
    # name, else by its favourites knob (a store that was renamed), so a second one is never made
    # while one exists. The scan is done in TCL.
    node = nuke.toNode(FAV_STORE)
    if node is not None and 'favourites' in node.knobs():
        return node
    name = nuke.tcl('set r {}; foreach n [nodes] {if {[lsearch [knobs $n] favourites] >= 0} '
                    '{set r [value $n.name]; break}}; set r')
    return nuke.toNode(name) if name else None


def _make_fav_store():
    # A plain NoOp above everything else in the script, with a Backdrop named for it. The favourites
    # are one hidden text knob on it, so they are saved, copied and undone with the script itself.
    # `inputs 0` stops Nuke wiring a new node to whatever is selected; its input is hidden.
    # The top left of the existing nodes (a node that was never placed has a huge position: ignored).
    corner = nuke.tcl('set xs {}; set ys {}; foreach n [nodes] {set x [value $n.xpos]; set y [value $n.ypos]; '
                      'if {abs($x) < 1000000 && abs($y) < 1000000} {lappend xs $x; lappend ys $y}}; '
                      'list [lindex [lsort -real $xs] 0] [lindex [lsort -real $ys] 0]').split()
    try:
        x, y = int(float(corner[0])), int(float(corner[1])) - 250
    except (ValueError, IndexError):
        x, y = 0, -250
    name = free_name(FAV_STORE)       # another node may already have the name
    nuke.tcl('NoOp {inputs 0 hide_input true name %s xpos %d ypos %d tile_color 0x555555ff note_font_size %d selected false '
             'label "Connect favourites\\nStored here, do not delete" addUserKnob {1 favourites +INVISIBLE}}'
             % (name, x, y, LABEL_SIZE))
    node = nuke.toNode(name)
    backdrop_around([node], 'Connect Favourites')
    return node


def _fav_read(store):
    # The favourites saved in the store node as {'name', 'uuid', 'role'} dicts, or None when its text
    # cannot be read (so a failed read is never mistaken for "no favourites").
    import json
    try:
        raw = json.loads(store['favourites'].value() or '[]')
    except ValueError:
        return None
    if not isinstance(raw, list):
        return None
    out = []
    for item in raw:
        if isinstance(item, dict) and item.get('name'):
            out.append({'name': str(item['name']), 'uuid': str(item.get('uuid', '')),
                        'role': str(item.get('role', ''))})
        elif not isinstance(item, dict):
            out.append({'name': str(item), 'uuid': '', 'role': ''})
    return out


def fav_load():
    # The favourites of this script, from the store node. A Connect node is kept with its UUID and
    # role (parent / dummy / child); every child is its own entry, so two children of one parent are
    # two favourites. A parent or dummy is found again by UUID if it is renamed. Any other node, and
    # every entry from before UUIDs (a plain name string), is found by name.
    store = _fav_store()
    return (_fav_read(store) or []) if store is not None else []


@undoable('Favourites')
def fav_save(entries):
    # Writes the favourites into the store node (made, with its Backdrop, the first time).
    import json
    store = _fav_store()
    if store is None:
        store = _make_fav_store()
    store['favourites'].setValue(json.dumps(entries))
    return True


def fav_remove(entry):
    # Takes one favourite out of the store node. If the node is missing or its text cannot be read, nothing
    # is written (an empty list would wipe every favourite) and the user is told. Returns True when removed.
    store = _fav_store()
    entries = _fav_read(store) if store is not None else None
    if entries is None:
        nuke.message('The Connect_Favourites node was not found or could not be read, so nothing was removed.')
        return False
    return fav_save([e for e in entries if e != entry])


def fav_entries():
    # (entry, node) for every saved favourite that exists in the open script.
    out = []
    for entry in fav_load():
        node = nuke.toNode(entry['name'])
        if entry['uuid'] and (node is None or uuid_of(node) != entry['uuid']):
            node = find_parent(entry['uuid']) if entry['role'] != 'child' else None
        if node is not None:
            out.append((entry, node))
    return out


def _fav_key(entry):
    # What makes two favourites the same one: a child is told apart by its name, a parent or dummy by
    # its UUID, anything else by its name.
    if entry['uuid'] and entry['role'] == 'child':
        return ('child', entry['uuid'], entry['name'])
    if entry['uuid']:
        return ('group', entry['uuid'])
    return ('name', entry['name'])


def add_favourites(nodes):
    # Adds nodes to the favourites. Returns how many were new.
    entries = fav_load()
    added = 0
    for x in nodes:
        connect = 'connectNode' in x.knobs()
        role = ('child' if is_child_node(x) else 'dummy' if is_dummy(x) else 'parent') if connect else ''
        entry = {'name': x.fullName(), 'uuid': ensure_ids(x) if connect else '', 'role': role}
        if _fav_key(entry) in [_fav_key(e) for e in entries]:
            continue
        entries.append(entry)
        added += 1
    if added and not fav_save(entries):
        return 0
    return added


def offer_parents(nodes):
    # A plain node (not a Connect node) that is favourited can have a Connect parent, so children can be
    # connected to it from the Ctrl+Tab list. Asks once for all the plain nodes that have none yet and
    # makes them on a yes. Returns the parents made.
    plain = [x for x in nodes if 'connectNode' not in x.knobs()
             and not [p for p in children_of(x) if not is_dummy(p)]]
    if not plain:
        return []
    if not nuke.ask('Create a Connect parent for %s, so children can be connected to it?'
                    % ', '.join(x.name() for x in plain)):
        return []
    return [make_node(source=x, base=x.name()) for x in plain]


def add_favourite(node=None):
    # The Add to Favourites button on a Connect or dummy node (and the Quick Connect row).
    node = node if node is not None else nuke.thisNode()
    if add_favourites([node]):
        nuke.message(node.name() + ' added to Favourites.')
    else:
        nuke.message(node.name() + ' is already in Favourites.')


def create_child():
    # The Create Child button: one more child wired to this node's parent.
    connect_to(nuke.thisNode())


def selected_nodes_safe():
    # nuke.selectedNodes(), with the TCL selection as a fallback.
    sel = list(nuke.selectedNodes())
    if not sel:
        try:
            for ident in nuke.tcl('selected_nodes').split():
                n = nuke.toNode(nuke.tcl('value %s.name' % ident))
                if n is not None:
                    sel.append(n)
        except Exception:
            pass
    return sel


@undoable('Duplicate Connect child')
def duplicate_child(node):
    # Another child of the same parent, placed right next to this one. Returns it, or None.
    up = up_of(node)
    parent = up if up is not None and 'connectNode' in up.knobs() and not is_child_node(up) \
        else find_parent(uuid_of(node), skip=node)
    if parent is None:
        nuke.message('%s has no parent to make another child of.' % node.name())
        return None
    return make_node(source=parent, pos=(node.xpos() + node.screenWidth() + 30, node.ypos()))


def favourite_rows(resolved, groups):
    # The rows of the Favourites tree. resolved = [(entry, node)] from fav_entries, groups from
    # connect_groups. A plain node is a row of its own. A Connect group is a row for its parent (a
    # plain heading when the parent itself is not a favourite) with its favourited children nested
    # below, each told apart as "instance N of M" of that parent.
    # Each row is {'text': [name, type, source], 'entry', 'node', 'role', 'children': [...]}.
    by_uuid = {}
    for parent, kids in groups:
        by_uuid.setdefault(uuid_of(parent), (parent, kids))
    parent_entry = {}
    child_entries = {}
    rows = []
    for entry, node in resolved:
        if not entry['uuid']:
            rows.append({'text': [node.fullName(), 'Node (%s)' % node.Class(), ''], 'entry': entry,
                         'node': node, 'role': 'node', 'children': []})
        elif entry['role'] == 'child':
            child_entries.setdefault(uuid_of(node), []).append((entry, node))
        else:
            parent_entry[uuid_of(node)] = entry
    wanted = set(parent_entry) | set(child_entries)
    for uid in sorted(wanted):
        if uid not in by_uuid:
            for entry, node in child_entries.get(uid, []):
                rows.append({'text': [node.fullName(), 'Connect child - no parent found', ''], 'entry': entry,
                             'node': node, 'role': 'child', 'children': []})
            continue
        parent, kids = by_uuid[uid]
        kind = 'dummy' if is_dummy(parent) else 'parent'
        head = {'text': [parent.fullName(), 'Connect %s (%d child%s)' % (kind, len(kids), '' if len(kids) == 1 else 'ren'),
                         describe(parent)[0]],
                'entry': parent_entry.get(uid), 'node': parent, 'role': kind, 'children': []}
        if head['entry'] is None:
            head['text'][1] += ' - not a favourite'
        for entry, node in sorted(child_entries.get(uid, []), key=lambda en: _natural(en[1].name())):
            number = [k.fullName() for k in kids].index(node.fullName()) + 1 if node.fullName() in \
                [k.fullName() for k in kids] else 0
            head['children'].append({'text': [node.fullName(), 'Connect child - instance %d of %d' % (number, len(kids)),
                                              describe(node)[0]],
                                     'entry': entry, 'node': node, 'role': 'child', 'children': []})
        rows.append(head)
    return sorted(rows, key=lambda r: r['text'][0].lower())


_fav_panel = None
_fav_auto = [True]   # the Auto zoom tick, kept while Nuke is open


def favourites_panel():
    # Floating, non-modal tree of the favourites: a Connect parent with its favourited children
    # (each one an "instance N of M") nested below it, plain nodes beside them. Add Child puts the
    # new child under the last spot the mouse was over the Node Graph; Connect makes the first pair
    # next to the node, like everywhere else; Duplicate puts the copy next to the one it is made from.
    global _fav_panel
    try:
        from PySide6 import QtWidgets, QtGui, QtCore
    except ImportError:
        from PySide2 import QtWidgets, QtGui, QtCore
    if _fav_panel is not None:
        _close(_fav_panel)

    dlg = QtWidgets.QDialog(QtWidgets.QApplication.activeWindow())
    dlg.setWindowTitle('Favourites')
    dlg.resize(620, 400)
    layout = QtWidgets.QVBoxLayout(dlg)
    top = QtWidgets.QHBoxLayout()
    search = QtWidgets.QLineEdit()
    search.setPlaceholderText('Filter favourites')
    top.addWidget(search)
    auto = QtWidgets.QCheckBox('Auto')
    auto.setToolTip('Zoom to a favourite as soon as you pick it in the list')
    auto.setChecked(_fav_auto[0])
    top.addWidget(auto)
    layout.addLayout(top)
    table = QtWidgets.QTreeWidget()
    table.setHeaderLabels(['Favourite', 'Type', 'Source'])
    table.setColumnWidth(0, 230)
    table.setColumnWidth(1, 230)
    layout.addWidget(table)
    shown = []
    dim = QtGui.QBrush(QtGui.QColor(150, 150, 150))

    class GraphMouse(QtCore.QObject):
        # While the panel is open, remembers the last spot the mouse was over the Node Graph, as a
        # pixel inside it, so a child added from the panel (where the mouse is over the panel, not
        # the graph) goes under that spot in the view as it is when you click.
        def __init__(self, parent):
            QtCore.QObject.__init__(self, parent)
            self.spot = None
            self.watched = [w for w in QtWidgets.QApplication.allWidgets() if w.isVisible() and _is_graph(w)]
            for w in self.watched:
                w.installEventFilter(self)
            where = QtGui.QCursor.pos()
            for w in self.watched:
                if w.rect().contains(w.mapFromGlobal(where)):
                    self.spot = (w, w.mapFromGlobal(where))

        def eventFilter(self, obj, ev):
            if ev.type() == QtCore.QEvent.MouseMove:
                self.spot = (obj, obj.mapFromGlobal(QtGui.QCursor.pos()))
            return False

        def graph_pos(self):
            if self.spot is None:
                return None
            try:
                return _to_graph(self.spot[0], self.spot[1])
            except RuntimeError:   # the graph widget was closed
                self.spot = None
                return None

        def stop(self, *_):
            for w in self.watched:
                try:
                    w.removeEventFilter(self)
                except RuntimeError:
                    pass

    mouse = GraphMouse(dlg)
    dlg.finished.connect(mouse.stop)

    def matches(row, text):
        return any(text in cell.lower() for cell in row['text']) or any(matches(c, text) for c in row['children'])

    def add_item(row, parent_item):
        item = QtWidgets.QTreeWidgetItem(row['text'])
        item.setData(0, QtCore.Qt.UserRole, len(shown))
        shown.append((row['entry'], row['node'], row['role']))
        if row['entry'] is None:
            font = item.font(0)
            font.setItalic(True)
            for col in range(3):
                item.setFont(col, font)
                item.setForeground(col, dim)
        if parent_item is None:
            table.addTopLevelItem(item)
        else:
            parent_item.addChild(item)
        for child in row['children']:
            add_item(child, item)
        item.setExpanded(True)

    def fill(*_):
        table.clear()
        del shown[:]
        text = search.text().lower()
        for row in favourite_rows(fav_entries(), connect_groups()[0]):
            if not text or matches(row, text):
                add_item(row, None)
        sync_buttons()

    def current():
        item = table.currentItem()
        index = item.data(0, QtCore.Qt.UserRole) if item is not None else None
        return shown[index] if index is not None else None

    def add(*_):
        sel = selected_nodes_safe()
        if not sel:
            nuke.message('No node selected in the Node Graph. Click a node there, then click Add Selected.')
            return
        add_favourites(sel)
        offer_parents(sel)
        fill()

    def open_props(*_):
        row = current()
        if row is not None:
            row[1].showControlPanel()

    def zoom(*_):
        row = current()
        if row is not None:
            jump(row[1])

    def picked(*_):
        # A click or arrow key on a row: zoom to it when Auto is ticked.
        sync_buttons()
        if auto.isChecked():
            zoom()

    def remove(*_):
        row = current()
        if row is not None and row[0] is not None:
            fav_remove(row[0])
            fill()

    def made(node):
        fill()
        if node is not None and auto.isChecked():
            jump(node)

    def connect(*_):
        row = current()
        if row is not None:
            made(connect_to(row[1]))

    def add_child(*_):
        row = current()
        if row is not None:
            made(connect_to(row[1], at=mouse.graph_pos()))

    def duplicate(*_):
        row = current()
        if row is not None:
            made(duplicate_child(row[1]))

    def toggle_auto(*_):
        _fav_auto[0] = auto.isChecked()

    buttons = {}
    for line_buttons in ([('Add Selected', add), ('Open Properties', open_props), ('Zoom', zoom),
                          ('Remove', remove), ('Refresh', fill)],
                         [('Connect', connect), ('Add Child', add_child), ('Duplicate', duplicate)]):
        row_buttons = QtWidgets.QHBoxLayout()
        for label, func in line_buttons:
            button = QtWidgets.QPushButton(label)
            button.clicked.connect(func)
            row_buttons.addWidget(button)
            buttons[label] = button
        layout.addLayout(row_buttons)

    def sync_buttons():
        # Connect makes the pair for a plain node, Add Child and Duplicate are for Connect favourites.
        row = current()
        role = row[2] if row is not None else None
        buttons['Connect'].setEnabled(role == 'node')
        buttons['Add Child'].setEnabled(role in ('parent', 'dummy', 'child'))
        buttons['Duplicate'].setEnabled(role == 'child')
        buttons['Remove'].setEnabled(row is not None and row[0] is not None)

    search.textChanged.connect(fill)
    auto.toggled.connect(toggle_auto)
    table.itemClicked.connect(picked)
    table.currentItemChanged.connect(picked)
    table.itemDoubleClicked.connect(open_props)
    fill()
    _fav_panel = dlg
    dlg.show()


def upgrade(n):
    # Brings a Connect node made by an earlier version up to this one: UUID and role (a child
    # takes its parent's UUID), the target name now saved with the node, the identity knobs moved to the
    # end, the current callback and the current button commands.
    # Running it on a current node only refreshes its callback and button commands.
    legacy_child = is_child_node(n)
    legacy = n['connectParentUUID'].value() if 'connectParentUUID' in n.knobs() else ''
    if not legacy and 'connectParent' in n.knobs() and n['connectParent'].value():
        old = nuke.toNode(n['connectParent'].value())
        if old is not None and 'connectNode' in old.knobs():
            legacy = ensure_ids(old)
    for name in ('connectParentUUID', 'connectParent', 'connectSeen'):
        if name in n.knobs():
            n.removeKnob(n[name])
    # Identity knobs go last (see make_node): take them out and put them back at the end.
    kept = {}
    for name in ('connectChecked', 'connectSource', 'connectUUID', 'connectRole'):
        if name in n.knobs():
            kept[name] = n[name].value()
            n.removeKnob(n[name])
    if 'connectRename' not in n.knobs():
        n.addKnob(rename_knob(base_of(n)))      # before the identity knobs, which are put back last
    ensure_ids(n)
    for name, value in kept.items():
        n[name].setValue(value)
    ensure_ids(n, child=legacy_child)
    if legacy:
        n['connectUUID'].setValue(legacy)
    n['connectNode'].clearFlag(nuke.DO_NOT_WRITE)
    n['connectNode'].setFlag(nuke.INVISIBLE)
    up = up_of(n)
    if up is not None and not n['connectNode'].value():
        n['connectNode'].setValue(up.name())
    src = real_source(n)
    if src is not None:
        n['connectSource'].setValue(src.name())
    colour = hex(role_color(n, CONNECT_COLOR))
    n['knobChanged'].setValue(CALLBACK.replace('OK_COLOR', colour))
    n['updateUI'].setValue(UPDATE)
    n['onCreate'].setValue(CREATE)
    n['label'].setValue(node_label(n.Class() == 'Dot', is_dummy(n)))
    for name, code in BUTTON_CODE.items():
        if name in n.knobs():
            n[name].setCommand(code)


_render_check_installed = False


def disconnected_connects():
    # Every Connect node, in the root and inside Groups, that leads to no real source: no wire, or a
    # chain of Connect nodes that ends nowhere. Such a node passes nothing on, so a render is blank.
    return [x for x in every_connect() if not describe(x)[1]]


def every_connect():
    # Every Connect node of the script, in the root and inside Groups. A node needs all three identity
    # knobs, so a node of another tool that has a knob of the same name is left alone.
    return [x for x in nuke.allNodes(recurseGroups=True)
            if live(x) is not None and all(k in x.knobs() for k in ('connectNode', 'connectUUID', 'connectRole'))]


def check_all_connects():
    # Menu / Ctrl+Tab command: reports every Connect node that has no source, wherever it is.
    total = len(every_connect())
    bad = disconnected_connects()
    if not total:
        nuke.message('No Connect nodes in this script.')
    elif not bad:
        nuke.message('All %d Connect node(s) are connected.' % total)
    else:
        listing = [x.fullName() + '  (' + describe(x)[0] + ')' for x in bad]
        nuke.message('%d of %d Connect node(s) have no source:' % (len(bad), total) + chr(10) * 2 + chr(10).join(listing))


def check_before_render():
    # Registered as a before-render callback: stops a render, naming the nodes, instead of letting it
    # write blank frames.
    try:
        bad = disconnected_connects()
    except Exception:
        # The check itself must never stop a render it does not understand.
        import traceback
        traceback.print_exc()
        return
    if bad:
        names = ', '.join(x.fullName() for x in bad[:20]) + (' ...' if len(bad) > 20 else '')
        raise RuntimeError('Render stopped: %d Connect node(s) have no source: %s. '
                           'Wire them (Pick Selected Node) or delete them.' % (len(bad), names))


def install_render_check():
    # The farm needs this module in its plugin path and `import connect_node` in init.py.
    global _render_check_installed
    if not _render_check_installed:
        nuke.addBeforeRender(check_before_render)
        _render_check_installed = True


@undoable('Update Connect nodes')
def upgrade_nodes():
    # Menu command: upgrade every Connect node in the graph.
    nodes = all_connects()
    for n in nodes:
        upgrade(n)
    nuke.message('Updated %d Connect node(s).' % len(nodes))


def quick_connect():
    # Ctrl+Tab. Left column: with a node selected, type a name and press Enter to make the parent
    # and its first child (empty = the node's own name); the list has one row per parent, with its
    # child count: pick one (arrow keys or a click) and Enter adds a child wired to that parent. The first rows,
    # Favourites..., are always there. Right column: the other Connect actions. Tab switches
    # column. New children appear where the mouse is.
    try:
        from PySide6 import QtWidgets, QtGui, QtCore
    except ImportError:
        from PySide2 import QtWidgets, QtGui, QtCore
    global _quick
    if _quick is not None:
        _close(_quick)

    origin = cursor_graph_pos()
    sel = nuke.selectedNodes()
    src = sel[0] if len(sel) == 1 else None

    rows = group_rows(connect_groups()[0])
    colours = {'parent': QtGui.QColor(31, 184, 200), 'dummy': QtGui.QColor(240, 144, 24)}
    gold = QtGui.QBrush(QtGui.QColor(240, 200, 40))

    # The right column is the menu: every action except Quick Connect itself. Connect Selected
    # Node also places its child at the mouse.
    actions = [(label, (lambda: make_on_selected(origin)) if func is make_on_selected else func)
               for label, func in ACTIONS[1:]]

    dlg = QtWidgets.QDialog(QtWidgets.QApplication.activeWindow(),
                            QtCore.Qt.Popup | QtCore.Qt.FramelessWindowHint)
    dlg.setMinimumWidth(640)
    layout = QtWidgets.QHBoxLayout(dlg)
    layout.setContentsMargins(6, 6, 6, 6)

    left = QtWidgets.QVBoxLayout()
    box = QtWidgets.QLineEdit()
    if src is not None:
        box.setPlaceholderText('Name for %s  (Enter)' % src.name())
    else:
        box.setPlaceholderText('Select a node first, or pick a Connect below')
    left.addWidget(box)
    lst = QtWidgets.QListWidget()
    lst.setFocusPolicy(QtCore.Qt.NoFocus)
    lst.setMinimumHeight(240)
    left.addWidget(lst)
    layout.addLayout(left, 3)

    right = QtWidgets.QVBoxLayout()
    heading = QtWidgets.QLabel('Connect menu  (Tab)')
    right.addWidget(heading)
    menu_list = QtWidgets.QListWidget()
    menu_list.setFocusPolicy(QtCore.Qt.NoFocus)
    menu_list.setMinimumHeight(240)
    for index, (label, _func) in enumerate(actions):
        item = QtWidgets.QListWidgetItem(label)
        item.setData(QtCore.Qt.UserRole, index)
        if label == CHECK_LABEL:
            bold = item.font()
            bold.setBold(True)
            item.setFont(bold)
            item.setForeground(QtGui.QBrush(QtGui.QColor(255, 110, 90)))
        menu_list.addItem(item)
    right.addWidget(menu_list)
    layout.addLayout(right, 2)

    active = [lst]

    def switch(to):
        active[0] = to
        for other in (lst, menu_list):
            if other is not to:
                other.setCurrentRow(-1)
        if to.currentRow() < 0 and to.count():
            to.setCurrentRow(0)

    def fill(*_):
        text = box.text().strip().lower()
        lst.clear()
        # Permanent first row: never filtered out, opens the Favourites panel.
        fav_item = QtWidgets.QListWidgetItem('Favourites...')
        fav_item.setData(QtCore.Qt.UserRole, FAV_ROW)
        fav_item.setForeground(gold)
        lst.addItem(fav_item)
        if src is not None and 'connectNode' in src.knobs():
            add_item = QtWidgets.QListWidgetItem('Add %s to Favourites' % src.name())
            add_item.setData(QtCore.Qt.UserRole, FAV_ADD)
            add_item.setForeground(gold)
            lst.addItem(add_item)
        for low, name, label, kind in rows:
            if text and text not in low and text not in name.lower():
                continue
            item = QtWidgets.QListWidgetItem(label)
            item.setData(QtCore.Qt.UserRole, name)
            item.setForeground(QtGui.QBrush(colours[kind]))
            lst.addItem(item)
        lst.setCurrentRow(-1)
        active[0] = lst

    def run_action(*_):
        item = menu_list.currentItem()
        if item is None:
            return
        func = actions[item.data(QtCore.Qt.UserRole)][1]
        dlg.close()
        func()

    def go(*_):
        if active[0] is menu_list and menu_list.currentItem() is not None:
            run_action()
            return
        item = lst.currentItem()
        dlg.close()
        if item is not None:
            target = item.data(QtCore.Qt.UserRole)
            if target == FAV_ROW:
                favourites_panel()
                return
            if target == FAV_ADD:
                add_favourite(src)
                return
            node = nuke.toNode(target)
            if node is not None:
                connect_to(node, at=origin)
            return
        if src is None:
            nuke.message('Select a node in the Node Graph first, then press Ctrl+Tab.')
            return
        base = box.text().strip().replace(' ', '_') or src.name()
        connect_to(src, base, at=origin)

    class Keys(QtCore.QObject):
        def eventFilter(self, obj, ev):
            if ev.type() != QtCore.QEvent.KeyPress:
                return False
            if ev.key() in (QtCore.Qt.Key_Down, QtCore.Qt.Key_Up):
                current = active[0]
                row = current.currentRow() + (1 if ev.key() == QtCore.Qt.Key_Down else -1)
                current.setCurrentRow(max(-1, min(current.count() - 1, row)))
                return True
            if ev.key() == QtCore.Qt.Key_Tab:
                switch(menu_list if active[0] is lst else lst)
                return True
            return False

    keys = Keys(dlg)
    box.installEventFilter(keys)
    box.textChanged.connect(fill)
    box.returnPressed.connect(go)
    lst.itemClicked.connect(lambda *_: (active.__setitem__(0, lst), go()))
    menu_list.itemClicked.connect(run_action)
    fill()
    pos = QtGui.QCursor.pos()
    dlg.move(pos.x() - 20, pos.y() - 20)
    _quick = dlg
    dlg.show()
    box.setFocus()


_quick = None
# Row id of the permanent Favourites entry in the Quick Connect list. Not a valid node name.
FAV_ROW = '<favourites>'
# Row id of "Add <selected Connect> to Favourites", shown when a Connect node is selected.
FAV_ADD = '<add favourite>'


CHECK_LABEL = 'Check All Connect Nodes'

ACTIONS = [
    ('Quick Connect (Ctrl+Tab)', quick_connect),
    (CHECK_LABEL, check_all_connects),
    ('Connect Selected Node', make_on_selected),
    ('Create Dummy Node', lambda: make_node(dummy=True)),
    ('List All Connects', list_all),
    ('Broken Nodes', list_broken),
    ('Repair All Broken', repair_all_broken),
    ('Tidy', tidy),
    ('Favourites Panel', favourites_panel),
    ('Open Source Properties', open_selected_source),
]


def show_menu():
    choice = nuke.choice('Connect', 'What do you want to do?', [label for label, _ in ACTIONS])
    if choice is not None:
        ACTIONS[choice][1]()


# Only runs when pasted into the Script Editor. Importing from menu.py does nothing.
if __name__ == '__main__':
    show_menu()
