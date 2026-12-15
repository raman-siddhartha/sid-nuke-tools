import sidee_cc
sidee_cc.install_menu()

import sid_alpha_edge
sid_alpha_edge.install_menu()

import sid_lens_flare
sid_lens_flare.install_menu()

import sid_edge_extend
sid_edge_extend.install_menu()

import sid_light_wrap
sid_light_wrap.install_menu()

import sid_focus_breathing
sid_focus_breathing.install_menu()

import sid_lens_aberrations
sid_lens_aberrations.install_menu()

import nuke
import connect_node
connect_node.install_render_check()
connect_node.install_create_hook()
_cm = nuke.menu('Nodes').addMenu('Sid', icon=None).addMenu('Connect')
_cm.addCommand('Quick Connect', connect_node.quick_connect, 'ctrl+Tab', shortcutContext=2)
_cm.addCommand('Connect Selected Node', connect_node.make_on_selected)
_cm.addCommand('Create Dummy Node', lambda: connect_node.make_node(dummy=True))
_cm.addSeparator()
_cm.addCommand('List All Connect Nodes', connect_node.list_all)
_cm.addCommand('Check All Connect Nodes', connect_node.check_all_connects, 'shift+alt+c', shortcutContext=2)
_cm.addCommand('Broken Nodes', connect_node.list_broken)
_cm.addCommand('Repair All Broken', connect_node.repair_all_broken)
_cm.addCommand('Favourites Panel', connect_node.favourites_panel, 'shift+Tab', shortcutContext=2)
_cm.addSeparator()
_mm = _cm.addMenu('Maintenance')
_mm.addCommand('Tidy', connect_node.tidy, 'shift+alt+t', shortcutContext=2)
_mm.addCommand('Open Source Properties', connect_node.open_selected_source)
_mm.addCommand('Update Old Connect Nodes', connect_node.upgrade_nodes)
