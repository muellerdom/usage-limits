"""Native StatusNotifierItem top-bar strip and D-Bus menu for Linux."""
from pathlib import Path

try:
    from gi.repository import Gio, GLib
except ImportError:
    Gio = GLib = None

SNI_XML = """
<node>
  <interface name="org.kde.StatusNotifierItem">
    <property name="Category" type="s" access="read"/>
    <property name="Id" type="s" access="read"/>
    <property name="Title" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="WindowId" type="i" access="read"/>
    <property name="IconThemePath" type="s" access="read"/>
    <property name="Menu" type="o" access="read"/>
    <property name="ItemIsMenu" type="b" access="read"/>
    <property name="IconName" type="s" access="read"/>
    <property name="IconPixmap" type="a(iiay)" access="read"/>
    <property name="OverlayIconName" type="s" access="read"/>
    <property name="OverlayIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionIconName" type="s" access="read"/>
    <property name="AttentionIconPixmap" type="a(iiay)" access="read"/>
    <property name="AttentionMovieName" type="s" access="read"/>
    <method name="ContextMenu"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="Activate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="SecondaryActivate"><arg name="x" type="i" direction="in"/><arg name="y" type="i" direction="in"/></method>
    <method name="ProvideXdgActivationToken"><arg name="token" type="s" direction="in"/></method>
    <method name="XAyatanaSecondaryActivate"><arg name="timestamp" type="u" direction="in"/></method>
    <method name="Scroll"><arg name="delta" type="i" direction="in"/><arg name="orientation" type="s" direction="in"/></method>
    <signal name="NewTitle"/>
    <signal name="NewIcon"/>
    <signal name="NewStatus"><arg name="status" type="s"/></signal>
    <signal name="NewMenu"/>
  </interface>
</node>
"""

MENU_XML = """
<node>
  <interface name="com.canonical.dbusmenu">
    <property name="Version" type="u" access="read"/>
    <property name="TextDirection" type="s" access="read"/>
    <property name="Status" type="s" access="read"/>
    <property name="IconThemePath" type="as" access="read"/>
    <method name="GetLayout">
      <arg type="i" name="parentId" direction="in"/>
      <arg type="i" name="recursionDepth" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="u" name="revision" direction="out"/>
      <arg type="(ia{sv}av)" name="layout" direction="out"/>
    </method>
    <method name="GetGroupProperties">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="as" name="propertyNames" direction="in"/>
      <arg type="a(ia{sv})" name="properties" direction="out"/>
    </method>
    <method name="GetProperty">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="name" direction="in"/>
      <arg type="v" name="value" direction="out"/>
    </method>
    <method name="Event">
      <arg type="i" name="id" direction="in"/>
      <arg type="s" name="eventId" direction="in"/>
      <arg type="v" name="data" direction="in"/>
      <arg type="u" name="timestamp" direction="in"/>
    </method>
    <method name="EventGroup">
      <arg type="a(isvu)" name="events" direction="in"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <method name="AboutToShow">
      <arg type="i" name="id" direction="in"/>
      <arg type="b" name="needUpdate" direction="out"/>
    </method>
    <method name="AboutToShowGroup">
      <arg type="ai" name="ids" direction="in"/>
      <arg type="ai" name="updatesNeeded" direction="out"/>
      <arg type="ai" name="idErrors" direction="out"/>
    </method>
    <signal name="LayoutUpdated">
      <arg type="u" name="revision"/>
      <arg type="i" name="parent"/>
    </signal>
  </interface>
</node>
"""


def _item_props(item):
    if item["separator"]:
        return {
            "type": GLib.Variant("s", "separator"),
            "visible": GLib.Variant("b", True),
        }
    props = {
        "type": GLib.Variant("s", "standard"),
        "label": GLib.Variant("s", item["label"]),
        "enabled": GLib.Variant("b", item.get("enabled", True)),
        "visible": GLib.Variant("b", True),
    }
    if item.get("icon_name"):
        props["icon-name"] = GLib.Variant("s", item["icon_name"])
    elif item.get("icon_png"):
        props["icon-data"] = GLib.Variant("ay", item["icon_png"])
    return props


class StatusPanel:
    """Single wide StatusNotifierItem (empty IconPixmap) + native D-Bus menu."""

    def __init__(self, on_open=None, index=0):
        if Gio is None:
            raise RuntimeError("PyGObject (gi.repository.Gio) is unavailable")
        self.index = index
        if index:
            # Waybar removes an item when its D-Bus owner disappears.
            self.bus = Gio.DBusConnection.new_for_address_sync(
                Gio.dbus_address_get_for_bus_sync(Gio.BusType.SESSION, None),
                Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)
        else:
            self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.on_open = on_open
        self.icon_path = ""
        self.title = "Usage Limits"
        self.revision = 1
        self._next_id = 1
        self._menu_key = None
        self.items = []
        self._callbacks = {}
        self._regs = []
        self._watch_id = 0

        sni_info = Gio.DBusNodeInfo.new_for_xml(SNI_XML).interfaces[0]
        menu_info = Gio.DBusNodeInfo.new_for_xml(MENU_XML).interfaces[0]
        self._regs.append(self.bus.register_object(
            "/StatusNotifierItem", sni_info, self._sni_call, self._sni_prop, None))
        self._regs.append(self.bus.register_object(
            "/MenuBar", menu_info, self._menu_call, self._menu_prop, None))
        self._watch_id = Gio.bus_watch_name_on_connection(
            self.bus,
            "org.kde.StatusNotifierWatcher",
            Gio.BusNameWatcherFlags.NONE,
            self._register_watcher,
            None,
        )

    def _register_watcher(self, *_args):
        try:
            self.bus.call_sync(
                "org.kde.StatusNotifierWatcher",
                "/StatusNotifierWatcher",
                "org.kde.StatusNotifierWatcher",
                "RegisterStatusNotifierItem",
                GLib.Variant("(s)", ("/StatusNotifierItem",)),
                None,
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
        except GLib.Error:
            pass

    def update(self, icon_path, title, menu_items):
        icon_changed = str(icon_path) != self.icon_path
        title_changed = title != self.title
        self.icon_path = str(icon_path)
        self.title = title
        menu_key = tuple(
            (bool(e.get("separator")), e.get("label", ""), e.get("enabled", True),
             e.get("icon_name", ""), e.get("icon_png"))
            for e in menu_items
        )
        menu_changed = menu_key != self._menu_key
        if menu_changed:
            self._menu_key = menu_key
            self.items = []
            self._callbacks = {}
            for entry in menu_items:
                item_id = self._next_id
                self._next_id += 1
                item = dict(entry, id=item_id)
                self.items.append(item)
                if item.get("callback") is not None:
                    self._callbacks[item_id] = item["callback"]
            self.revision += 1
        else:
            for item, entry in zip(self.items, menu_items):
                cb = entry.get("callback")
                if cb is not None:
                    self._callbacks[item["id"]] = cb
        if icon_changed:
            self.bus.emit_signal(
                None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewIcon", None)
        if title_changed:
            self.bus.emit_signal(
                None, "/StatusNotifierItem", "org.kde.StatusNotifierItem", "NewTitle", None)
        if menu_changed:
            self.bus.emit_signal(
                None, "/MenuBar", "com.canonical.dbusmenu", "LayoutUpdated",
                GLib.Variant("(ui)", (self.revision, 0)))

    def close(self):
        if self._watch_id:
            Gio.bus_unwatch_name(self._watch_id)
            self._watch_id = 0
        for reg in self._regs:
            self.bus.unregister_object(reg)
        self._regs.clear()
        if self.index and not self.bus.is_closed():
            self.bus.close_sync(None)

    def _sni_prop(self, _conn, _sender, _path, _iface, name):
        empty_pixmaps = GLib.Variant("a(iiay)", [])
        values = {
            "Category": GLib.Variant("s", "ApplicationStatus"),
            "Id": GLib.Variant("s", f"usage-limits-{self.index}" if self.index else "usage-limits"),
            "Title": GLib.Variant("s", self.title),
            "Status": GLib.Variant("s", "Active"),
            "WindowId": GLib.Variant("i", 0),
            "IconThemePath": GLib.Variant("s", str(Path(self.icon_path).parent) if self.icon_path else ""),
            "Menu": GLib.Variant("o", "/MenuBar"),
            "ItemIsMenu": GLib.Variant("b", True),
            "IconName": GLib.Variant("s", self.icon_path),
            "IconPixmap": empty_pixmaps,
            "OverlayIconName": GLib.Variant("s", ""),
            "OverlayIconPixmap": empty_pixmaps,
            "AttentionIconName": GLib.Variant("s", ""),
            "AttentionIconPixmap": empty_pixmaps,
            "AttentionMovieName": GLib.Variant("s", ""),
        }
        return values.get(name)

    def _sni_call(self, _conn, _sender, _path, _iface, _method, _params, invocation):
        invocation.return_value(None)

    def _menu_prop(self, _conn, _sender, _path, _iface, name):
        values = {
            "Version": GLib.Variant("u", 3),
            "TextDirection": GLib.Variant("s", "ltr"),
            "Status": GLib.Variant("s", "normal"),
            "IconThemePath": GLib.Variant("as", []),
        }
        return values.get(name)

    def _node_variant(self, item_id, depth):
        if item_id == 0:
            children = []
            if depth != 0:
                for item in self.items:
                    children.append(GLib.Variant("(ia{sv}av)", (item["id"], _item_props(item), [])))
            return (0, {"children-display": GLib.Variant("s", "submenu")}, children)
        for item in self.items:
            if item["id"] == item_id:
                return (item["id"], _item_props(item), [])
        return (item_id, {}, [])

    def _menu_call(self, _conn, _sender, _path, _iface, method, params, invocation):
        if method == "GetLayout":
            parent_id, depth, _prop_names = params.unpack()
            layout = self._node_variant(parent_id, depth)
            invocation.return_value(GLib.Variant("(u(ia{sv}av))", (self.revision, layout)))
        elif method == "GetGroupProperties":
            ids, _prop_names = params.unpack()
            by_id = {item["id"]: _item_props(item) for item in self.items}
            result = [(i, by_id[i]) for i in ids if i in by_id]
            invocation.return_value(GLib.Variant("(a(ia{sv}))", (result,)))
        elif method == "GetProperty":
            item_id, name = params.unpack()
            for item in self.items:
                if item["id"] == item_id:
                    prop = _item_props(item).get(name, GLib.Variant("s", ""))
                    invocation.return_value(GLib.Variant("(v)", (prop,)))
                    return
            invocation.return_value(GLib.Variant("(v)", (GLib.Variant("s", ""),)))
        elif method == "Event":
            item_id, event_id, _data, _ts = params.unpack()
            invocation.return_value(None)
            if event_id == "clicked" and item_id in self._callbacks:
                self._callbacks[item_id]()
        elif method == "EventGroup":
            events = params.unpack()[0]
            invocation.return_value(GLib.Variant("(ai)", ([],)))
            for item_id, event_id, _data, _ts in events:
                if event_id == "clicked" and item_id in self._callbacks:
                    self._callbacks[item_id]()
        elif method == "AboutToShow":
            invocation.return_value(GLib.Variant("(b)", (False,)))
            if self.on_open:
                GLib.idle_add(lambda: (self.on_open(), False)[1])
        elif method == "AboutToShowGroup":
            invocation.return_value(GLib.Variant("(aiai)", ([], [])))
            if self.on_open:
                GLib.idle_add(lambda: (self.on_open(), False)[1])
        else:
            invocation.return_value(None)
